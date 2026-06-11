from __future__ import annotations

import json
import re
import socket
from dataclasses import dataclass


class QmpError(RuntimeError):
    pass


@dataclass(frozen=True)
class RamMapping:
    guest_base: int
    gpa_base: int
    size: int
    host_base: int


class QmpClient:
    def __init__(self, host: str, port: int, timeout: float = 2.0) -> None:
        self.host = host
        self.port = port
        self.timeout = timeout
        self._socket: socket.socket | None = None
        self._reader = None
        self._writer = None

    def connect(self) -> "QmpClient":
        self._socket = socket.create_connection((self.host, self.port), timeout=self.timeout)
        self._socket.settimeout(self.timeout)
        self._reader = self._socket.makefile("r", encoding="utf-8", newline="\n")
        self._writer = self._socket.makefile("w", encoding="utf-8", newline="\n")

        greeting = self._read_message()
        if "QMP" not in greeting:
            raise QmpError(f"Unexpected QMP greeting: {greeting}")
        response = self._execute("qmp_capabilities")
        if response.get("error"):
            raise QmpError(f"qmp_capabilities failed: {response['error']}")
        return self

    def close(self) -> None:
        if self._writer is not None:
            self._writer.close()
            self._writer = None
        if self._reader is not None:
            self._reader.close()
            self._reader = None
        if self._socket is not None:
            self._socket.close()
            self._socket = None

    def run_hmp(self, command: str) -> str:
        response = self._execute("human-monitor-command", arguments={"command-line": command})
        if response.get("error"):
            raise QmpError(f"HMP command failed for {command!r}: {response['error']}")
        result = response.get("return")
        if not isinstance(result, str):
            raise QmpError(f"Unexpected HMP result for {command!r}: {result!r}")
        return result

    def gva_to_gpa(self, gva: int) -> int:
        return parse_gva_to_gpa(self.run_hmp(f"gva2gpa 0x{gva:x}"))

    def gpa_to_hva(self, gpa: int) -> int:
        return parse_gpa_to_hva(self.run_hmp(f"gpa2hva 0x{gpa:x}"))

    def get_ram_mapping(self) -> RamMapping:
        raw = self.run_hmp("info mtree -f")
        partial = parse_mtree_ram(raw)
        host_base = self.gpa_to_hva(partial.gpa_base)
        try:
            guest_base = self.find_direct_map_gva_base(partial.gpa_base)
        except QmpError:
            guest_base = partial.gpa_base
        return RamMapping(guest_base=guest_base, gpa_base=partial.gpa_base, size=partial.size, host_base=host_base)

    def find_direct_map_gva_base(self, expected_gpa: int) -> int:
        for base in (0x80000000, 0xA0000000):
            try:
                gpa = self.gva_to_gpa(base)
            except QmpError:
                continue
            if gpa == expected_gpa:
                return base
        raise QmpError(f"No direct-map GVA base matched GPA 0x{expected_gpa:X}")

    def _execute(self, command: str, arguments: dict[str, object] | None = None) -> dict[str, object]:
        payload: dict[str, object] = {"execute": command}
        if arguments is not None:
            payload["arguments"] = arguments
        self._write_message(payload)
        while True:
            response = self._read_message()
            if "event" in response:
                continue
            return response

    def _write_message(self, payload: dict[str, object]) -> None:
        if self._writer is None:
            raise QmpError("QMP socket is not connected.")
        self._writer.write(json.dumps(payload))
        self._writer.write("\n")
        self._writer.flush()

    def _read_message(self) -> dict[str, object]:
        if self._reader is None:
            raise QmpError("QMP socket is not connected.")
        line = self._reader.readline()
        if not line:
            raise QmpError("QMP connection closed unexpectedly.")
        return json.loads(line)


def parse_hex(value: str) -> int:
    return int(value.strip().lower().removeprefix("0x"), 16)


def parse_mtree_ram(output: str) -> RamMapping:
    range_re = re.compile(r"(?i)^([0-9a-f]+)-([0-9a-f]+).*\(prio[^)]*ram[^)]*\)")
    chosen: tuple[int, int] | None = None
    for line in output.splitlines():
        match = range_re.search(line.strip())
        if not match:
            continue
        start = parse_hex(match.group(1))
        end = parse_hex(match.group(2))
        if end < start:
            continue
        size = end - start + 1
        if chosen is None or size > chosen[1] or (size == chosen[1] and start < chosen[0]):
            chosen = (start, size)
    if chosen is None:
        raise QmpError("No RAM ranges found in info mtree output.")
    return RamMapping(guest_base=0, gpa_base=chosen[0], size=chosen[1], host_base=0)


def parse_gva_to_gpa(output: str) -> int:
    lower = output.lower()
    if "unmapped" in lower:
        raise QmpError(output.strip())
    match = re.search(r"(?i)gpa:\s*(0x[0-9a-f]+|[0-9a-f]+)", output)
    if not match:
        raise QmpError(f"Unable to parse gva2gpa output: {output!r}")
    return parse_hex(match.group(1))


def parse_gpa_to_hva(output: str) -> int:
    lower = output.lower()
    if "unmapped" in lower:
        raise QmpError(output.strip())
    matches = re.findall(r"(?i)0x[0-9a-f]+|[0-9a-f]+", output)
    if not matches:
        raise QmpError(f"Unable to parse gpa2hva output: {output!r}")
    return parse_hex(matches[-1])
