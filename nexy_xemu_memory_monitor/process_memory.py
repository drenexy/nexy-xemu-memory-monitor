from __future__ import annotations

import ctypes
from ctypes import wintypes
from dataclasses import dataclass


PROCESS_VM_READ = 0x0010
PROCESS_QUERY_INFORMATION = 0x0400
MEM_COMMIT = 0x1000
PAGE_GUARD = 0x100
PAGE_NOACCESS = 0x01
READABLE_PROTECTIONS = {
    0x02,
    0x04,
    0x08,
    0x20,
    0x40,
    0x80,
}

kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)


class MEMORY_BASIC_INFORMATION(ctypes.Structure):
    _fields_ = [
        ("BaseAddress", ctypes.c_void_p),
        ("AllocationBase", ctypes.c_void_p),
        ("AllocationProtect", wintypes.DWORD),
        ("PartitionId", wintypes.WORD),
        ("RegionSize", ctypes.c_size_t),
        ("State", wintypes.DWORD),
        ("Protect", wintypes.DWORD),
        ("Type", wintypes.DWORD),
    ]


@dataclass(frozen=True)
class MemoryRegion:
    base_address: int
    region_size: int
    state: int
    protect: int
    type: int

    @property
    def is_readable(self) -> bool:
        if self.state != MEM_COMMIT:
            return False
        if self.protect & PAGE_GUARD or self.protect & PAGE_NOACCESS:
            return False
        return (self.protect & 0xFF) in READABLE_PROTECTIONS


class ProcessMemoryError(RuntimeError):
    pass


class ProcessMemoryReader:
    def __init__(self, pid: int) -> None:
        self.pid = pid
        self._handle = kernel32.OpenProcess(PROCESS_VM_READ | PROCESS_QUERY_INFORMATION, False, pid)
        if not self._handle:
            raise ProcessMemoryError(f"OpenProcess failed for PID {pid}: {ctypes.get_last_error()}")

    def close(self) -> None:
        if self._handle:
            kernel32.CloseHandle(self._handle)
            self._handle = None

    def __enter__(self) -> "ProcessMemoryReader":
        return self

    def __exit__(self, exc_type, exc, exc_tb) -> None:
        self.close()
        return None

    def read(self, address: int, size: int) -> bytes:
        if size <= 0:
            return b""
        buffer = (ctypes.c_ubyte * size)()
        bytes_read = ctypes.c_size_t()
        ok = kernel32.ReadProcessMemory(
            self._handle,
            ctypes.c_void_p(address),
            ctypes.byref(buffer),
            size,
            ctypes.byref(bytes_read),
        )
        if not ok:
            raise ProcessMemoryError(
                f"ReadProcessMemory failed at 0x{address:016X} for {size} bytes: {ctypes.get_last_error()}"
            )
        return bytes(buffer[: bytes_read.value])

    def iter_regions(self) -> list[MemoryRegion]:
        regions: list[MemoryRegion] = []
        mbi = MEMORY_BASIC_INFORMATION()
        address = 0
        while True:
            result = kernel32.VirtualQueryEx(
                self._handle,
                ctypes.c_void_p(address),
                ctypes.byref(mbi),
                ctypes.sizeof(mbi),
            )
            if result == 0:
                break
            base_address = int(mbi.BaseAddress or 0)
            region_size = int(mbi.RegionSize)
            if region_size <= 0:
                break
            regions.append(
                MemoryRegion(
                    base_address=base_address,
                    region_size=region_size,
                    state=int(mbi.State),
                    protect=int(mbi.Protect),
                    type=int(mbi.Type),
                )
            )
            next_address = base_address + region_size
            if next_address <= address:
                break
            address = next_address
        return regions
