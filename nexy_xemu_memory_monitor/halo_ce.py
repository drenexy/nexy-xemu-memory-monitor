from __future__ import annotations

import csv
import struct
import subprocess
from dataclasses import dataclass

from .process_memory import MemoryRegion, ProcessMemoryReader
from .qmp import QmpClient, RamMapping


MAP_NAME_ADDR = 0x2E37CD
GAME_ENGINE_GLOBALS_ADDR = 0x2F9110
GAME_CAN_SCORE_ADDR = 0x2FABF0
GAME_TIME_GLOBALS_PTR_ADDR = 0x2F8CA0
PLAYER_DATUM_ARRAY_ADDR = 0x2FAD28
OBJECT_HEADER_ADDR = 0x2FC6AC
PLAYER_CONTROL_PTR_ADDR = 0x276794
LOOK_YAW_RATE_ADDR = 0x2E4684
LOOK_PITCH_RATE_ADDR = 0x2E4694
OBSERVER_CAMERA_BASE_ADDR = 0x271550
PLAYER_CONTROL_STRIDE = 0x40
OBSERVER_CAMERA_STRIDE = 668
DIRECT_MAP_GVA_BASES = (0x80000000, 0xA0000000)


@dataclass(frozen=True)
class HaloPlayerProbe:
    index: int
    name: str
    static_addr: int
    object_handle: int
    dynamic_addr: int
    x: float
    y: float
    z: float


@dataclass(frozen=True)
class HaloCeProbe:
    map_name: str
    engine_ptr: int
    can_score: bool
    in_game_active: bool
    ticks: int
    player_count: int
    players: list[HaloPlayerProbe]


@dataclass(frozen=True)
class HaloCameraProbe:
    local_index: int
    player_control_addr: int
    desired_yaw: float
    desired_pitch: float
    look_yaw_rate: float
    look_pitch_rate: float
    observer_x: float
    observer_y: float
    observer_z: float
    observer_aim_x: float
    observer_aim_y: float
    observer_aim_z: float


class GuestMemoryBridge:
    def __init__(
        self,
        process_reader: ProcessMemoryReader,
        ram_mapping: RamMapping,
        qmp: QmpClient | None = None,
    ) -> None:
        self.process_reader = process_reader
        self.ram_mapping = ram_mapping
        self.qmp = qmp
        self._translation_cache: dict[int, int] = {}

    def close(self) -> None:
        if self.qmp is not None:
            self.qmp.close()
            self.qmp = None
        self.process_reader.close()

    def can_translate(self, guest_virtual_address: int) -> bool:
        try:
            self.translate(guest_virtual_address)
        except RuntimeError:
            return False
        return True

    def translate(self, guest_virtual_address: int) -> int:
        base = self.ram_mapping.guest_base
        if base and base <= guest_virtual_address < base + self.ram_mapping.size:
            return self.ram_mapping.host_base + (guest_virtual_address - base)

        for direct_base in DIRECT_MAP_GVA_BASES:
            if direct_base <= guest_virtual_address < direct_base + self.ram_mapping.size:
                return self.ram_mapping.host_base + (guest_virtual_address - direct_base)

        if self.qmp is not None:
            cached = self._translation_cache.get(guest_virtual_address)
            if cached is not None:
                return cached
            gpa = self.qmp.gva_to_gpa(guest_virtual_address)
            gpa_offset = gpa - self.ram_mapping.gpa_base
            if 0 <= gpa_offset < self.ram_mapping.size:
                host_address = self.ram_mapping.host_base + gpa_offset
                self._translation_cache[guest_virtual_address] = host_address
                return host_address

        if not base and 0 <= guest_virtual_address < self.ram_mapping.size:
            return self.ram_mapping.host_base + guest_virtual_address

        raise RuntimeError(
            f"Guest virtual address 0x{guest_virtual_address:08X} does not fall within the discovered RAM mapping."
        )

    def read_bytes(self, guest_virtual_address: int, size: int) -> bytes:
        host_address = self.translate(guest_virtual_address)
        data = self.process_reader.read(host_address, size)
        if len(data) < size:
            raise RuntimeError(
                f"Short guest read at 0x{guest_virtual_address:08X}: expected {size} bytes, got {len(data)}"
            )
        return data

    def read_u32(self, guest_virtual_address: int) -> int:
        return int.from_bytes(self.read_bytes(guest_virtual_address, 4), byteorder="little", signed=False)

    def read_s32(self, guest_virtual_address: int) -> int:
        return int.from_bytes(self.read_bytes(guest_virtual_address, 4), byteorder="little", signed=True)

    def read_u16(self, guest_virtual_address: int) -> int:
        return int.from_bytes(self.read_bytes(guest_virtual_address, 2), byteorder="little", signed=False)

    def read_f32(self, guest_virtual_address: int) -> float:
        return struct.unpack("<f", self.read_bytes(guest_virtual_address, 4))[0]

    def read_ascii(self, guest_virtual_address: int, max_bytes: int) -> str:
        data = self.read_bytes(guest_virtual_address, max_bytes)
        end = data.find(b"\x00")
        if end >= 0:
            data = data[:end]
        return data.decode("ascii", errors="ignore").strip()

    def read_utf16le(self, guest_virtual_address: int, max_bytes: int) -> str:
        data = self.read_bytes(guest_virtual_address, max_bytes)
        chars: list[str] = []
        for index in range(0, len(data) - 1, 2):
            value = data[index] | (data[index + 1] << 8)
            if value == 0:
                break
            chars.append(chr(value))
        return "".join(chars).strip()


def find_xemu_pid() -> int | None:
    result = subprocess.run(
        ["tasklist", "/FI", "IMAGENAME eq xemu.exe", "/FO", "CSV", "/NH"],
        check=False,
        capture_output=True,
        text=True,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    if result.returncode != 0:
        return None
    lines = result.stdout.strip().splitlines()
    if not lines or "No tasks are running" in lines[0]:
        return None
    row = next(csv.reader([lines[0]]), None)
    if not row or len(row) < 2:
        return None
    try:
        return int(row[1])
    except ValueError:
        return None


def build_guest_bridge(
    pid: int,
    qmp_host: str = "127.0.0.1",
    qmp_port: int = 4444,
    allow_scan_fallback: bool = False,
) -> GuestMemoryBridge:
    process_reader = ProcessMemoryReader(pid)
    try:
        qmp = QmpClient(qmp_host, qmp_port).connect()
        ram_mapping = qmp.get_ram_mapping()
    except Exception as exc:
        if not allow_scan_fallback:
            process_reader.close()
            raise RuntimeError(
                f"QMP connection failed at {qmp_host}:{qmp_port}. Start Xemu with QMP enabled, "
                "or enable Experimental RAM scan fallback."
            ) from exc
        ram_mapping = discover_ram_mapping(process_reader)
        return GuestMemoryBridge(process_reader, ram_mapping)
    return GuestMemoryBridge(process_reader, ram_mapping, qmp=qmp)


def discover_ram_mapping(process_reader: ProcessMemoryReader) -> RamMapping:
    candidate_regions: list[tuple[int, MemoryRegion]] = []
    minimum_span = max(OBJECT_HEADER_ADDR, PLAYER_DATUM_ARRAY_ADDR, GAME_ENGINE_GLOBALS_ADDR) + 0x1000
    for region in process_reader.iter_regions():
        if not region.is_readable:
            continue
        if region.region_size < minimum_span:
            continue
        score = _score_region(process_reader, region)
        if score > 0:
            candidate_regions.append((score, region))

    if not candidate_regions:
        raise RuntimeError("Unable to discover an Xemu guest RAM region from host memory.")

    candidate_regions.sort(key=lambda item: item[0], reverse=True)
    region = candidate_regions[0][1]
    return RamMapping(guest_base=0, gpa_base=0, size=region.region_size, host_base=region.base_address)


def _score_region(process_reader: ProcessMemoryReader, region: MemoryRegion) -> int:
    score = 0
    map_name = _safe_ascii(process_reader, region.base_address + MAP_NAME_ADDR, 32)
    if map_name and _looks_like_map_name(map_name):
        score += 5

    engine_ptr = _safe_u32(process_reader, region.base_address + GAME_ENGINE_GLOBALS_ADDR)
    if engine_ptr is not None:
        score += 1
        if 0 < engine_ptr < region.region_size:
            score += 3

    player_datum_array = _safe_u32(process_reader, region.base_address + PLAYER_DATUM_ARRAY_ADDR)
    if player_datum_array and 0 < player_datum_array < region.region_size:
        score += 4
        player_count = _safe_u16(process_reader, region.base_address + player_datum_array + 0x2E)
        elem_size = _safe_u16(process_reader, region.base_address + player_datum_array + 0x22)
        first_elem = _safe_u32(process_reader, region.base_address + player_datum_array + 0x34)
        if player_count is not None and 0 < player_count <= 16:
            score += 4
        if elem_size is not None and 0 < elem_size < 0x400:
            score += 2
        if first_elem is not None and 0 < first_elem < region.region_size:
            score += 3
            player_name = _safe_utf16le(process_reader, region.base_address + first_elem + 0x4, 24)
            if player_name:
                score += 6

    object_header = _safe_u32(process_reader, region.base_address + OBJECT_HEADER_ADDR)
    if object_header and 0 < object_header < region.region_size:
        score += 3

    return score


def _looks_like_map_name(value: str) -> bool:
    lowered = value.lower()
    return lowered.replace("_", "").isalnum() and len(lowered) >= 3


def _safe_u32(process_reader: ProcessMemoryReader, address: int) -> int | None:
    try:
        return int.from_bytes(process_reader.read(address, 4), byteorder="little", signed=False)
    except Exception:
        return None


def _safe_u16(process_reader: ProcessMemoryReader, address: int) -> int | None:
    try:
        return int.from_bytes(process_reader.read(address, 2), byteorder="little", signed=False)
    except Exception:
        return None


def _safe_ascii(process_reader: ProcessMemoryReader, address: int, size: int) -> str:
    try:
        data = process_reader.read(address, size)
    except Exception:
        return ""
    end = data.find(b"\x00")
    if end >= 0:
        data = data[:end]
    try:
        value = data.decode("ascii", errors="ignore").strip()
    except Exception:
        return ""
    if not value:
        return ""
    if any(ord(char) < 32 or ord(char) > 126 for char in value):
        return ""
    return value


def _safe_utf16le(process_reader: ProcessMemoryReader, address: int, size: int) -> str:
    try:
        data = process_reader.read(address, size)
    except Exception:
        return ""
    chars: list[str] = []
    for index in range(0, len(data) - 1, 2):
        value = data[index] | (data[index + 1] << 8)
        if value == 0:
            break
        if value < 32 or value > 126:
            return ""
        chars.append(chr(value))
    return "".join(chars).strip()


def probe_halo_ce(guest: GuestMemoryBridge) -> HaloCeProbe:
    map_name = guest.read_ascii(MAP_NAME_ADDR, 32)
    engine_ptr = guest.read_u32(GAME_ENGINE_GLOBALS_ADDR)
    can_score = False
    if engine_ptr != 0:
        can_score = guest.read_u32(GAME_CAN_SCORE_ADDR) == 0

    ticks = 0
    in_game_active = False
    game_time_globals = guest.read_u32(GAME_TIME_GLOBALS_PTR_ADDR)
    if _is_valid_guest_pointer(guest, game_time_globals, 16):
        in_game_active = guest.read_bytes(game_time_globals + 1, 1)[0] != 0
        game_ticks = guest.read_u32(game_time_globals + 12)
        if game_ticks > 0:
            ticks = game_ticks - 1

    players = read_players(guest)
    return HaloCeProbe(
        map_name=map_name,
        engine_ptr=engine_ptr,
        can_score=can_score,
        in_game_active=in_game_active,
        ticks=ticks,
        player_count=len(players),
        players=players,
    )


def read_camera_probe(guest: GuestMemoryBridge, local_index: int) -> HaloCameraProbe:
    player_control_base = guest.read_u32(PLAYER_CONTROL_PTR_ADDR)
    if not _is_valid_guest_pointer(guest, player_control_base, PLAYER_CONTROL_STRIDE):
        raise RuntimeError("Player control pointer is not available yet.")

    player_control_addr = player_control_base + (local_index * PLAYER_CONTROL_STRIDE)
    if not _is_valid_guest_pointer(guest, player_control_addr, PLAYER_CONTROL_STRIDE):
        raise RuntimeError(f"Local player {local_index + 1} camera/control slot is not available yet.")
    observer_addr = OBSERVER_CAMERA_BASE_ADDR + (local_index * OBSERVER_CAMERA_STRIDE)

    return HaloCameraProbe(
        local_index=local_index,
        player_control_addr=player_control_addr,
        desired_yaw=guest.read_f32(player_control_addr + 0x1C),
        desired_pitch=guest.read_f32(player_control_addr + 0x20),
        look_yaw_rate=guest.read_f32(LOOK_YAW_RATE_ADDR + local_index * 4),
        look_pitch_rate=guest.read_f32(LOOK_PITCH_RATE_ADDR + local_index * 4),
        observer_x=guest.read_f32(observer_addr + 0x00),
        observer_y=guest.read_f32(observer_addr + 0x04),
        observer_z=guest.read_f32(observer_addr + 0x08),
        observer_aim_x=guest.read_f32(observer_addr + 0x20),
        observer_aim_y=guest.read_f32(observer_addr + 0x24),
        observer_aim_z=guest.read_f32(observer_addr + 0x28),
    )


def read_players(guest: GuestMemoryBridge) -> list[HaloPlayerProbe]:
    player_datum_array = guest.read_u32(PLAYER_DATUM_ARRAY_ADDR)
    if not _is_valid_guest_pointer(guest, player_datum_array, 0x38):
        return []
    player_count = guest.read_u16(player_datum_array + 0x2E)
    elem_size = guest.read_u16(player_datum_array + 0x22)
    first_elem = guest.read_u32(player_datum_array + 0x34)
    if player_count <= 0 or player_count > 16 or elem_size <= 0 or elem_size > 0x400:
        return []
    if not _is_valid_guest_pointer(guest, first_elem, elem_size):
        return []

    obj_header = guest.read_u32(OBJECT_HEADER_ADDR)
    if not _is_valid_guest_pointer(guest, obj_header, 0x38):
        return []
    obj_elem_size = guest.read_u16(obj_header + 0x22)
    obj_first = guest.read_u32(obj_header + 0x34)
    if obj_elem_size <= 0 or obj_elem_size > 0x400:
        obj_first = 0

    rows: list[HaloPlayerProbe] = []
    for index in range(min(player_count, 16)):
        static_addr = first_elem + (index * elem_size)
        if not _is_valid_guest_pointer(guest, static_addr, elem_size):
            continue
        name = guest.read_utf16le(static_addr + 0x4, 24)
        if not name:
            name = guest.read_ascii(static_addr + 0x4, 24)
        if not name:
            name = f"Player {index + 1}"

        object_handle = guest.read_s32(static_addr + 0x34)
        dynamic_addr = 0
        x = y = z = 0.0
        if object_handle != -1 and _is_valid_guest_pointer(guest, obj_first, 0x0C):
            object_entry_addr = obj_first + (object_handle & 0xFFFF) * obj_elem_size + 8
            if _is_valid_guest_pointer(guest, object_entry_addr, 4):
                dynamic_addr = guest.read_u32(object_entry_addr)
            if _is_valid_guest_pointer(guest, dynamic_addr, 0x18):
                x = guest.read_f32(dynamic_addr + 0xC)
                y = guest.read_f32(dynamic_addr + 0x10)
                z = guest.read_f32(dynamic_addr + 0x14)

        rows.append(
            HaloPlayerProbe(
                index=index,
                name=name,
                static_addr=static_addr,
                object_handle=object_handle,
                dynamic_addr=dynamic_addr,
                x=x,
                y=y,
                z=z,
            )
        )
    return rows


def _is_valid_guest_pointer(guest: GuestMemoryBridge, address: int, size: int = 1) -> bool:
    if address <= 0:
        return False
    if address in {0xB3B3B3B3, 0xB3B3B3B4, 0xCDCDCDCD, 0xCCCCCCCC, 0xFFFFFFFF}:
        return False
    if not guest.can_translate(address):
        return False
    if size <= 1:
        return True
    return guest.can_translate(address + size - 1)
