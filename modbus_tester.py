#!/usr/bin/env python3
"""Modbus test utility with master, slave and RTU sniffing modes."""

from __future__ import annotations

import argparse
import logging
import platform
import queue
import subprocess
import sys
import threading
import time
from dataclasses import dataclass
from types import SimpleNamespace
from typing import Iterable, Sequence


FUNCTION_NAMES = {
    1: "Read Coils",
    2: "Read Discrete Inputs",
    3: "Read Holding Registers",
    4: "Read Input Registers",
    5: "Write Single Coil",
    6: "Write Single Register",
    15: "Write Multiple Coils",
    16: "Write Multiple Registers",
}


class UserError(RuntimeError):
    pass


def default_serial_port() -> str:
    if platform.system().lower() == "windows":
        return "COM1"
    return "/dev/ttyUSB0"


def parse_int(value: str) -> int:
    try:
        return int(value, 0)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"valor inteiro invalido: {value!r}") from exc


def parse_values(raw_values: str | None) -> list[int]:
    if not raw_values:
        return []
    values = []
    try:
        for item in raw_values.replace(";", ",").split(","):
            item = item.strip()
            if item:
                values.append(int(item, 0))
    except ValueError as exc:
        raise UserError(f"--values contem valor invalido: {raw_values!r}") from exc
    return values


def import_pymodbus_client():
    try:
        from pymodbus.client import ModbusSerialClient, ModbusTcpClient
    except ImportError as exc:
        raise UserError(
            "Dependencia ausente. Instale com: py -m pip install -r requirements.txt"
        ) from exc
    return ModbusTcpClient, ModbusSerialClient


def call_modbus(method, *args, slave_id: int, **kwargs):
    """Call pymodbus methods across versions with different unit-id keyword names."""
    errors = []
    for keyword in ("device_id", "slave", "unit"):
        try:
            return method(*args, **{keyword: slave_id}, **kwargs)
        except TypeError as exc:
            errors.append(exc)
    raise errors[0]


def create_master_client(args):
    ModbusTcpClient, ModbusSerialClient = import_pymodbus_client()
    if args.transport == "tcp":
        return ModbusTcpClient(args.host, port=args.port, timeout=args.timeout)

    return ModbusSerialClient(
        port=args.serial_port,
        baudrate=args.baudrate,
        bytesize=args.bytesize,
        parity=args.parity,
        stopbits=args.stopbits,
        timeout=args.timeout,
    )


def run_master(args) -> int:
    if args.verbose:
        logging.basicConfig(level=logging.DEBUG, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

    exit_code, lines = execute_master_request(args)
    for line in lines:
        print(line)
    return exit_code


def execute_master_request(args) -> tuple[int, list[str]]:
    lines: list[str] = []

    values = parse_values(args.values)
    client = create_master_client(args)

    if not client.connect():
        raise UserError("Nao foi possivel conectar ao dispositivo Modbus.")

    try:
        function = args.function
        if function == 1:
            result = call_modbus(
                client.read_coils,
                args.address,
                count=args.quantity,
                slave_id=args.unit_id,
            )
        elif function == 2:
            result = call_modbus(
                client.read_discrete_inputs,
                args.address,
                count=args.quantity,
                slave_id=args.unit_id,
            )
        elif function == 3:
            result = call_modbus(
                client.read_holding_registers,
                args.address,
                count=args.quantity,
                slave_id=args.unit_id,
            )
        elif function == 4:
            result = call_modbus(
                client.read_input_registers,
                args.address,
                count=args.quantity,
                slave_id=args.unit_id,
            )
        elif function == 5:
            require_values(function, values, expected=1)
            result = call_modbus(
                client.write_coil,
                args.address,
                bool(values[0]),
                slave_id=args.unit_id,
            )
        elif function == 6:
            require_values(function, values, expected=1)
            result = call_modbus(
                client.write_register,
                args.address,
                values[0],
                slave_id=args.unit_id,
            )
        elif function == 15:
            require_values(function, values)
            result = call_modbus(
                client.write_coils,
                args.address,
                [bool(value) for value in values],
                slave_id=args.unit_id,
            )
        elif function == 16:
            require_values(function, values)
            result = call_modbus(
                client.write_registers,
                args.address,
                values,
                slave_id=args.unit_id,
            )
        else:
            raise UserError(f"Funcao nao suportada: {function}")

        lines.extend(format_master_result(args, result))
        return (1 if is_error_response(result) else 0), lines
    finally:
        client.close()


def require_values(function: int, values: Sequence[int], expected: int | None = None) -> None:
    if not values:
        raise UserError(f"A funcao {function} exige --values.")
    if expected is not None and len(values) != expected:
        raise UserError(f"A funcao {function} exige exatamente {expected} valor(es).")


def is_error_response(result) -> bool:
    return result is None or (hasattr(result, "isError") and result.isError())


def print_master_result(args, result) -> None:
    for line in format_master_result(args, result):
        print(line)


def format_master_result(args, result) -> list[str]:
    lines = [
        f"Unidade: {args.unit_id}",
        f"Funcao: {args.function} - {FUNCTION_NAMES.get(args.function, 'Desconhecida')}",
        f"Endereco inicial: {args.address}",
    ]

    if result is None:
        lines.append("Resposta: sem resposta")
        return lines
    if hasattr(result, "isError") and result.isError():
        lines.append(f"Erro Modbus: {result}")
        return lines

    if hasattr(result, "registers"):
        lines.append(f"Registradores: {result.registers}")
    elif hasattr(result, "bits"):
        lines.append(f"Bits: {result.bits[: args.quantity]}")
    else:
        lines.append(f"Resposta: {result}")
    return lines


def import_pymodbus_server():
    try:
        from pymodbus.datastore import ModbusSequentialDataBlock, ModbusServerContext

        try:
            from pymodbus.datastore import ModbusDeviceContext as DeviceContext
        except ImportError:
            from pymodbus.datastore import ModbusSlaveContext as DeviceContext

        from pymodbus.server import StartSerialServer, StartTcpServer
    except ImportError as exc:
        raise UserError(
            "Dependencia ausente. Instale com: py -m pip install -r requirements.txt"
        ) from exc

    try:
        from pymodbus.simulator.simdata import DataType, SimData
        from pymodbus.simulator.simdevice import SimDevice
    except ImportError:
        DataType = SimData = SimDevice = None

    return (
        ModbusSequentialDataBlock,
        ModbusServerContext,
        DeviceContext,
        StartTcpServer,
        StartSerialServer,
        DataType,
        SimData,
        SimDevice,
    )


def create_slave_context(args, server_objects):
    (
        ModbusSequentialDataBlock,
        ModbusServerContext,
        DeviceContext,
        _StartTcpServer,
        _StartSerialServer,
        DataType,
        SimData,
        SimDevice,
    ) = server_objects

    if SimDevice is not None and SimData is not None and DataType is not None:
        return SimDevice(
            args.unit_id,
            simdata=(
                [SimData(0, count=args.size, values=False, datatype=DataType.BITS)],
                [SimData(0, count=args.size, values=False, datatype=DataType.BITS)],
                [SimData(0, count=args.size, values=0, datatype=DataType.REGISTERS)],
                [SimData(0, count=args.size, values=0, datatype=DataType.REGISTERS)],
            ),
            use_bit_addressing=True,
        )

    store = DeviceContext(
        di=ModbusSequentialDataBlock(1, [0] * args.size),
        co=ModbusSequentialDataBlock(1, [0] * args.size),
        hr=ModbusSequentialDataBlock(1, [0] * args.size),
        ir=ModbusSequentialDataBlock(1, [0] * args.size),
    )

    try:
        return ModbusServerContext(devices={args.unit_id: store}, single=False)
    except TypeError:
        return ModbusServerContext(slaves={args.unit_id: store}, single=False)


def run_slave(args) -> int:
    server_objects = import_pymodbus_server()
    StartTcpServer = server_objects[3]
    StartSerialServer = server_objects[4]
    context = create_slave_context(args, server_objects)

    print(f"Servidor escravo Modbus iniciado. Unidade={args.unit_id}")
    if args.transport == "tcp":
        print(f"TCP {args.host}:{args.port}")
        StartTcpServer(context=context, address=(args.host, args.port))
    else:
        print(
            f"RTU {args.serial_port} {args.baudrate},{args.bytesize},{args.parity},{args.stopbits}"
        )
        StartSerialServer(
            context=context,
            port=args.serial_port,
            baudrate=args.baudrate,
            bytesize=args.bytesize,
            parity=args.parity,
            stopbits=args.stopbits,
        )
    return 0


def crc16_modbus(data: bytes) -> int:
    crc = 0xFFFF
    for byte in data:
        crc ^= byte
        for _ in range(8):
            if crc & 0x0001:
                crc = (crc >> 1) ^ 0xA001
            else:
                crc >>= 1
    return crc & 0xFFFF


@dataclass
class RtuFrame:
    payload: bytes
    crc_ok: bool
    received_crc: int | None
    calculated_crc: int | None


def split_rtu_frames(buffer: bytearray, idle_seconds: float) -> Iterable[bytes]:
    if buffer:
        yield bytes(buffer)
        buffer.clear()


def import_serial():
    try:
        import serial
    except ImportError as exc:
        raise UserError(
            "Dependencia ausente. Instale com: py -m pip install -r requirements.txt"
        ) from exc
    return serial


def parse_hex_bytes(raw_hex: str) -> bytes:
    cleaned = raw_hex.replace(",", " ").replace(";", " ").replace("-", " ")
    cleaned = "".join(part.strip() for part in cleaned.split())
    if len(cleaned) % 2:
        raise UserError(f"--hex precisa ter quantidade par de digitos: {raw_hex!r}")
    try:
        return bytes.fromhex(cleaned)
    except ValueError as exc:
        raise UserError(f"--hex contem bytes invalidos: {raw_hex!r}") from exc


def run_raw(args) -> int:
    serial = import_serial()
    request = parse_hex_bytes(args.hex)
    port = serial.Serial(
        port=args.serial_port,
        baudrate=args.baudrate,
        bytesize=args.bytesize,
        parity=args.parity,
        stopbits=args.stopbits,
        timeout=0.02,
        write_timeout=args.timeout,
    )

    response = bytearray()
    try:
        port.reset_input_buffer()
        port.reset_output_buffer()
        written = port.write(request)
        port.flush()
        print(f"TX ({written} bytes): {request.hex(' ').upper()}")

        deadline = time.monotonic() + args.timeout
        last_byte_at: float | None = None
        while time.monotonic() < deadline:
            data = port.read(256)
            now = time.monotonic()
            if data:
                response.extend(data)
                last_byte_at = now
                continue
            if response and last_byte_at is not None and now - last_byte_at >= args.idle_timeout:
                break

        if not response:
            print("RX: sem resposta")
            return 1

        print(f"RX ({len(response)} bytes): {bytes(response).hex(' ').upper()}")
        print_rtu_frame(bytes(response))
        return 0
    finally:
        port.close()


def exchange_raw(args) -> tuple[int, list[str]]:
    serial = import_serial()
    request = parse_hex_bytes(args.hex)
    port = serial.Serial(
        port=args.serial_port,
        baudrate=args.baudrate,
        bytesize=args.bytesize,
        parity=args.parity,
        stopbits=args.stopbits,
        timeout=0.02,
        write_timeout=args.timeout,
    )

    response = bytearray()
    lines: list[str] = []
    try:
        port.reset_input_buffer()
        port.reset_output_buffer()
        written = port.write(request)
        port.flush()
        lines.append(f"TX ({written} bytes): {request.hex(' ').upper()}")

        deadline = time.monotonic() + args.timeout
        last_byte_at: float | None = None
        while time.monotonic() < deadline:
            data = port.read(256)
            now = time.monotonic()
            if data:
                response.extend(data)
                last_byte_at = now
                continue
            if response and last_byte_at is not None and now - last_byte_at >= args.idle_timeout:
                break

        if not response:
            lines.append("RX: sem resposta")
            return 1, lines

        raw_response = bytes(response)
        lines.append(f"RX ({len(response)} bytes): {raw_response.hex(' ').upper()}")
        lines.extend(format_rtu_frame(raw_response))
        return 0, lines
    finally:
        port.close()


def run_sniff(args) -> int:
    serial = import_serial()
    port = serial.Serial(
        port=args.serial_port,
        baudrate=args.baudrate,
        bytesize=args.bytesize,
        parity=args.parity,
        stopbits=args.stopbits,
        timeout=0.02,
    )

    print(
        f"Sniffing RTU em {args.serial_port} {args.baudrate},{args.bytesize},{args.parity},{args.stopbits}"
    )
    print("Pressione Ctrl+C para encerrar.")

    buffer = bytearray()
    last_byte_at: float | None = None
    try:
        while True:
            data = port.read(256)
            now = time.monotonic()
            if data:
                buffer.extend(data)
                last_byte_at = now
                continue

            if buffer and last_byte_at is not None and now - last_byte_at >= args.idle_timeout:
                for raw_frame in split_rtu_frames(buffer, args.idle_timeout):
                    print_rtu_frame(raw_frame)
                last_byte_at = None
    except KeyboardInterrupt:
        if buffer:
            print_rtu_frame(bytes(buffer))
        print("\nSniffing encerrado.")
        return 0
    finally:
        port.close()


def print_rtu_frame(raw_frame: bytes) -> None:
    for line in format_rtu_frame(raw_frame):
        print(line)


def format_rtu_frame(raw_frame: bytes) -> list[str]:
    frame = parse_rtu_frame(raw_frame)
    lines = ["-" * 72, f"RAW: {raw_frame.hex(' ').upper()}"]

    if len(frame.payload) < 2:
        lines.append("Quadro curto demais para decodificar.")
        return lines

    unit_id = frame.payload[0]
    function = frame.payload[1]
    lines.append(f"ID={unit_id} Funcao={function} ({FUNCTION_NAMES.get(function, 'Desconhecida')})")
    if frame.received_crc is None or frame.calculated_crc is None:
        lines.append("CRC=ausente ou incompleto")
    else:
        lines.append(
            "CRC="
            + (
                "OK"
                if frame.crc_ok
                else f"INVALIDO recebido=0x{frame.received_crc:04X} calculado=0x{frame.calculated_crc:04X}"
            )
        )

    pdu = frame.payload[2:]
    decoded = decode_pdu(function, pdu)
    if decoded:
        lines.append(decoded)
    return lines


def parse_rtu_frame(raw_frame: bytes) -> RtuFrame:
    if len(raw_frame) < 4:
        return RtuFrame(raw_frame, False, None, None)

    payload = raw_frame[:-2]
    received_crc = raw_frame[-2] | (raw_frame[-1] << 8)
    calculated_crc = crc16_modbus(payload)
    return RtuFrame(payload, received_crc == calculated_crc, received_crc, calculated_crc)


def decode_pdu(function: int, pdu: bytes) -> str:
    if function & 0x80 and pdu:
        return f"Excecao Modbus: codigo={pdu[0]}"

    if function in (1, 2, 3, 4) and len(pdu) == 4:
        address = int.from_bytes(pdu[0:2], "big")
        quantity = int.from_bytes(pdu[2:4], "big")
        return f"Requisicao leitura: endereco={address} quantidade={quantity}"

    if function in (5, 6) and len(pdu) == 4:
        address = int.from_bytes(pdu[0:2], "big")
        value = int.from_bytes(pdu[2:4], "big")
        return f"Escrita simples: endereco={address} valor={value}"

    if function in (15, 16) and len(pdu) >= 5:
        address = int.from_bytes(pdu[0:2], "big")
        quantity = int.from_bytes(pdu[2:4], "big")
        byte_count = pdu[4]
        data = pdu[5 : 5 + byte_count]
        return (
            f"Escrita multipla: endereco={address} quantidade={quantity} "
            f"bytes={byte_count} dados={data.hex(' ').upper()}"
        )

    if pdu and len(pdu) == pdu[0] + 1:
        return f"Resposta dados: bytes={pdu[0]} dados={pdu[1:].hex(' ').upper()}"

    return f"PDU: {pdu.hex(' ').upper()}" if pdu else ""


def add_transport_args(parser: argparse.ArgumentParser, default_transport: str) -> None:
    parser.add_argument("--transport", choices=("tcp", "rtu"), default=default_transport)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=5020)
    parser.add_argument("--serial-port", default=default_serial_port())
    parser.add_argument("--baudrate", type=int, default=9600)
    parser.add_argument("--bytesize", type=int, choices=(5, 6, 7, 8), default=8)
    parser.add_argument("--parity", choices=("N", "E", "O", "M", "S"), default="N")
    parser.add_argument("--stopbits", type=float, choices=(1, 1.5, 2), default=1)


def list_serial_ports() -> list[str]:
    try:
        from serial.tools import list_ports
    except ImportError:
        return [default_serial_port()]

    ports = [port.device for port in list_ports.comports()]
    return ports or [default_serial_port()]


def launch_gui() -> int:
    try:
        import tkinter as tk
        from tkinter import messagebox, ttk
    except ImportError as exc:
        raise UserError("Tkinter nao esta disponivel nesta instalacao do Python.") from exc

    root = tk.Tk()
    root.title("Modbus Tester")
    root.geometry("980x720")
    app = ModbusTesterApp(root, tk, ttk, messagebox)
    root.protocol("WM_DELETE_WINDOW", app.close)
    root.mainloop()
    return 0


class ModbusTesterApp:
    def __init__(self, root, tk_module, ttk_module, messagebox_module) -> None:
        self.root = root
        self.tk = tk_module
        self.ttk = ttk_module
        self.messagebox = messagebox_module
        self.queue: queue.Queue[tuple[str, object]] = queue.Queue()
        self.sniff_stop = threading.Event()
        self.sniff_thread: threading.Thread | None = None
        self.slave_process: subprocess.Popen[str] | None = None
        self.serial_combos = []
        self.serial_status_labels = []
        self.serial_connect_buttons = []

        self._build_variables()
        self._build_ui()
        self._bind_serial_state_traces()
        self._set_serial_connected(False)
        self.root.after(100, self._drain_queue)

    def _build_variables(self) -> None:
        self.transport = self.tk.StringVar(value="rtu")
        self.host = self.tk.StringVar(value="127.0.0.1")
        self.port = self.tk.StringVar(value="5020")
        self.serial_port = self.tk.StringVar(value=default_serial_port())
        self.baudrate = self.tk.StringVar(value="9600")
        self.bytesize = self.tk.StringVar(value="8")
        self.parity = self.tk.StringVar(value="N")
        self.stopbits = self.tk.StringVar(value="1")
        self.serial_connected = self.tk.BooleanVar(value=False)
        self.request_mode = self.tk.StringVar(value="normal")
        self.unit_id = self.tk.StringVar(value="1")
        self.function = self.tk.StringVar(value="3 - Read Holding Registers")
        self.address = self.tk.StringVar(value="0")
        self.quantity = self.tk.StringVar(value="1")
        self.values = self.tk.StringVar(value="")
        self.timeout = self.tk.StringVar(value="2.0")
        self.slave_size = self.tk.StringVar(value="10000")
        self.raw_hex = self.tk.StringVar(value="01 04 00 00 00 01 31 CA")
        self.idle_timeout = self.tk.StringVar(value="0.05")

    def _build_ui(self) -> None:
        self.root.columnconfigure(0, weight=1)
        self.root.rowconfigure(0, weight=1)

        notebook = self.ttk.Notebook(self.root)
        notebook.grid(row=0, column=0, sticky="nsew", padx=10, pady=10)

        self.master_tab = self.ttk.Frame(notebook, padding=10)
        self.slave_tab = self.ttk.Frame(notebook, padding=10)
        self.sniff_tab = self.ttk.Frame(notebook, padding=10)
        notebook.add(self.master_tab, text="Mestre")
        notebook.add(self.slave_tab, text="Escravo")
        notebook.add(self.sniff_tab, text="Sniffer RTU")

        self._build_master_tab()
        self._build_slave_tab()
        self._build_sniff_tab()

    def _build_connection_fields(self, parent, row: int, include_tcp: bool) -> int:
        serial_ports = list_serial_ports()
        if self.serial_port.get() == default_serial_port() and serial_ports:
            self.serial_port.set(serial_ports[0])

        if include_tcp:
            transport_frame = self.ttk.LabelFrame(parent, text="Transporte", padding=8)
            transport_frame.grid(row=row, column=0, columnspan=6, sticky="ew", pady=(0, 8))
            transport_frame.columnconfigure(2, weight=1)
            self.ttk.Radiobutton(transport_frame, text="RTU", variable=self.transport, value="rtu").grid(row=0, column=0, sticky="w")
            self.ttk.Radiobutton(transport_frame, text="TCP", variable=self.transport, value="tcp").grid(row=0, column=1, sticky="w", padx=(12, 0))
            row += 1

            tcp_frame = self.ttk.LabelFrame(parent, text="TCP", padding=8)
            tcp_frame.columnconfigure(5, weight=1)
            self._labeled_entry(tcp_frame, "Host", self.host, 0, 0, width=18)
            self._labeled_entry(tcp_frame, "Porta", self.port, 0, 2, width=8)

            serial_frame = self._create_serial_frame(parent, serial_ports)

            def update_transport_fields(*_args) -> None:
                if self.transport.get() == "tcp":
                    serial_frame.grid_remove()
                    tcp_frame.grid(row=row, column=0, columnspan=6, sticky="ew", pady=(0, 8))
                else:
                    tcp_frame.grid_remove()
                    serial_frame.grid(row=row, column=0, columnspan=6, sticky="ew", pady=(0, 8))

            self.transport.trace_add("write", update_transport_fields)
            update_transport_fields()
            return row + 1

        serial_frame = self._create_serial_frame(parent, serial_ports)
        serial_frame.grid(row=row, column=0, columnspan=6, sticky="ew", pady=(0, 8))
        return row + 1

    def _create_serial_frame(self, parent, serial_ports: Sequence[str]):
        serial_frame = self.ttk.LabelFrame(parent, text="Serial RTU", padding=8)
        serial_frame.columnconfigure(15, weight=1)
        self.ttk.Label(serial_frame, text="Porta").grid(row=0, column=0, sticky="w")
        serial_combo = self.ttk.Combobox(serial_frame, textvariable=self.serial_port, values=serial_ports, width=14)
        serial_combo.grid(row=0, column=1, sticky="w", padx=(6, 12))
        self.serial_combos.append(serial_combo)
        self.ttk.Button(serial_frame, text="Atualizar", command=self._refresh_ports).grid(row=0, column=2, sticky="w", padx=(0, 12))
        self._labeled_entry(serial_frame, "Baud", self.baudrate, 0, 3, width=8)
        self._labeled_combo(serial_frame, "Bits", self.bytesize, ("5", "6", "7", "8"), 0, 5, width=5)
        self._labeled_combo(serial_frame, "Paridade", self.parity, ("N", "E", "O", "M", "S"), 0, 7, width=5)
        self._labeled_combo(serial_frame, "Stop", self.stopbits, ("1", "1.5", "2"), 0, 9, width=5)

        status_label = self.ttk.Label(serial_frame, text="● Desconectado", foreground="#b00020")
        status_label.grid(row=0, column=11, sticky="w", padx=(6, 12))
        connect_button = self.ttk.Button(serial_frame, text="Conectar", command=self.toggle_serial_connection)
        connect_button.grid(row=0, column=12, sticky="w")
        self.serial_status_labels.append(status_label)
        self.serial_connect_buttons.append(connect_button)
        return serial_frame

    def _build_master_tab(self) -> None:
        self.master_tab.columnconfigure(0, weight=1)
        self.master_tab.rowconfigure(6, weight=1)
        row = self._build_connection_fields(self.master_tab, 0, include_tcp=True)

        mode_frame = self.ttk.LabelFrame(self.master_tab, text="Tipo de envio", padding=8)
        mode_frame.grid(row=row, column=0, sticky="ew", pady=(0, 8))
        mode_frame.columnconfigure(2, weight=1)
        self.ttk.Radiobutton(mode_frame, text="Normal", variable=self.request_mode, value="normal").grid(row=0, column=0, sticky="w")
        self.ttk.Radiobutton(mode_frame, text="Raw RTU", variable=self.request_mode, value="raw").grid(row=0, column=1, sticky="w", padx=(12, 0))
        row += 1

        request = self.ttk.LabelFrame(self.master_tab, text="Requisicao", padding=8)
        request.grid(row=row, column=0, sticky="ew", pady=(0, 8))
        request.columnconfigure(12, weight=1)
        self._labeled_entry(request, "Unidade", self.unit_id, 0, 0, width=8)
        self._labeled_combo(
            request,
            "Funcao",
            self.function,
            tuple(f"{code} - {name}" for code, name in FUNCTION_NAMES.items()),
            0,
            2,
            width=28,
        )
        self._labeled_entry(request, "Endereco", self.address, 0, 4, width=8)
        self._labeled_entry(request, "Quantidade", self.quantity, 0, 6, width=8)
        self.value_widgets = self._labeled_entry(request, "Valores", self.values, 0, 8, width=18)
        self.timeout_widgets = self._labeled_entry(request, "Timeout", self.timeout, 0, 10, width=7)

        def update_values_visibility(*_args) -> None:
            function = int(self.function.get().split(" ", 1)[0])
            timeout_label, timeout_entry = self.timeout_widgets
            if function in (5, 6, 15, 16):
                for widget in self.value_widgets:
                    widget.grid()
                timeout_label.grid(row=0, column=10, sticky="w")
                timeout_entry.grid(row=0, column=11, sticky="w", padx=(6, 12))
            else:
                for widget in self.value_widgets:
                    widget.grid_remove()
                timeout_label.grid(row=0, column=8, sticky="w")
                timeout_entry.grid(row=0, column=9, sticky="w", padx=(6, 12))

        self.function.trace_add("write", update_values_visibility)
        update_values_visibility()
        request_row = row
        row += 1

        raw_request = self.ttk.LabelFrame(self.master_tab, text="Raw RTU", padding=8)
        raw_request.grid(row=row, column=0, sticky="ew", pady=(0, 8))
        raw_request.columnconfigure(7, weight=1)
        self._labeled_entry(raw_request, "Hex", self.raw_hex, 0, 0, width=52)
        self._labeled_entry(raw_request, "Timeout", self.timeout, 0, 2, width=7)
        self._labeled_entry(raw_request, "Idle", self.idle_timeout, 0, 4, width=7)

        raw_row = row

        def update_request_mode_visibility(*_args) -> None:
            if self.request_mode.get() == "raw":
                if self.transport.get() != "rtu":
                    self.transport.set("rtu")
                request.grid_remove()
                raw_request.grid(row=raw_row, column=0, sticky="ew", pady=(0, 8))
            else:
                request.grid(row=request_row, column=0, sticky="ew", pady=(0, 8))
                raw_request.grid_remove()

        def update_mode_for_transport(*_args) -> None:
            if self.transport.get() == "tcp" and self.request_mode.get() == "raw":
                self.request_mode.set("normal")

        self.request_mode.trace_add("write", update_request_mode_visibility)
        self.transport.trace_add("write", update_mode_for_transport)
        update_request_mode_visibility()
        row += 1

        actions = self.ttk.Frame(self.master_tab)
        actions.grid(row=row, column=0, sticky="ew", pady=(0, 8))
        self.send_request_button = self.ttk.Button(actions, text="Enviar requisicao", command=self.run_selected_request_gui)
        self.send_request_button.pack(side="left")
        self.ttk.Button(actions, text="Limpar respostas", command=lambda: self.clear_log(self.log)).pack(side="left", padx=(8, 0))
        self.transport.trace_add("write", lambda *_args: self._update_send_button_state())
        row += 1

        self.log = self.tk.Text(self.master_tab, height=18, wrap="word")
        self.log.grid(row=row, column=0, sticky="nsew")
        self.raw_log = self.log
        scrollbar = self.ttk.Scrollbar(self.master_tab, orient="vertical", command=self.log.yview)
        scrollbar.grid(row=row, column=1, sticky="ns")
        self.log.configure(yscrollcommand=scrollbar.set)

    def _build_slave_tab(self) -> None:
        self.slave_tab.columnconfigure(0, weight=1)
        self.slave_tab.rowconfigure(3, weight=1)
        row = self._build_connection_fields(self.slave_tab, 0, include_tcp=True)

        settings = self.ttk.LabelFrame(self.slave_tab, text="Servidor escravo", padding=8)
        settings.grid(row=row, column=0, sticky="ew", pady=(0, 8))
        settings.columnconfigure(5, weight=1)
        self._labeled_entry(settings, "Unidade", self.unit_id, 0, 0, width=8)
        self._labeled_entry(settings, "Tamanho", self.slave_size, 0, 2, width=10)
        row += 1

        actions = self.ttk.Frame(self.slave_tab)
        actions.grid(row=row, column=0, sticky="ew", pady=(0, 8))
        self.start_slave_button = self.ttk.Button(actions, text="Iniciar escravo", command=self.start_slave_gui)
        self.start_slave_button.pack(side="left")
        self.stop_slave_button = self.ttk.Button(actions, text="Parar", command=self.stop_slave_gui)
        self.stop_slave_button.pack(side="left", padx=(8, 0))
        self.ttk.Button(actions, text="Limpar log", command=lambda: self.clear_log(self.slave_log)).pack(side="left", padx=(8, 0))
        row += 1

        self.slave_log = self.tk.Text(self.slave_tab, height=18, wrap="word")
        self.slave_log.grid(row=row, column=0, sticky="nsew")
        slave_scrollbar = self.ttk.Scrollbar(self.slave_tab, orient="vertical", command=self.slave_log.yview)
        slave_scrollbar.grid(row=row, column=1, sticky="ns")
        self.slave_log.configure(yscrollcommand=slave_scrollbar.set)

    def _build_sniff_tab(self) -> None:
        self.sniff_tab.columnconfigure(0, weight=1)
        self.sniff_tab.rowconfigure(3, weight=1)
        row = self._build_connection_fields(self.sniff_tab, 0, include_tcp=False)

        options = self.ttk.LabelFrame(self.sniff_tab, text="Captura", padding=8)
        options.grid(row=row, column=0, sticky="ew", pady=(0, 8))
        self._labeled_entry(options, "Idle", self.idle_timeout, 0, 0, width=7)
        row += 1

        actions = self.ttk.Frame(self.sniff_tab)
        actions.grid(row=row, column=0, sticky="ew", pady=(0, 8))
        self.start_sniff_button = self.ttk.Button(actions, text="Iniciar captura", command=self.start_sniff_gui)
        self.start_sniff_button.pack(side="left")
        self.ttk.Button(actions, text="Parar", command=self.stop_sniff_gui).pack(side="left", padx=(8, 0))
        self.ttk.Button(actions, text="Limpar log", command=lambda: self.clear_log(self.sniff_log)).pack(side="left", padx=(8, 0))
        row += 1

        self.sniff_log = self.tk.Text(self.sniff_tab, height=18, wrap="word")
        self.sniff_log.grid(row=row, column=0, sticky="nsew")
        sniff_scrollbar = self.ttk.Scrollbar(self.sniff_tab, orient="vertical", command=self.sniff_log.yview)
        sniff_scrollbar.grid(row=row, column=1, sticky="ns")
        self.sniff_log.configure(yscrollcommand=sniff_scrollbar.set)

    def _labeled_entry(self, parent, label: str, variable, row: int, column: int, width: int):
        label_widget = self.ttk.Label(parent, text=label)
        entry_widget = self.ttk.Entry(parent, textvariable=variable, width=width)
        label_widget.grid(row=row, column=column, sticky="w")
        entry_widget.grid(row=row, column=column + 1, sticky="w", padx=(6, 12))
        return label_widget, entry_widget

    def _labeled_combo(self, parent, label: str, variable, values: Sequence[str], row: int, column: int, width: int) -> None:
        self.ttk.Label(parent, text=label).grid(row=row, column=column, sticky="w")
        self.ttk.Combobox(parent, textvariable=variable, values=values, width=width, state="readonly").grid(
            row=row, column=column + 1, sticky="w", padx=(6, 12)
        )

    def _bind_serial_state_traces(self) -> None:
        for variable in (self.serial_port, self.baudrate, self.bytesize, self.parity, self.stopbits):
            variable.trace_add("write", lambda *_args: self._set_serial_connected(False))

    def toggle_serial_connection(self) -> None:
        if self.serial_connected.get():
            self._set_serial_connected(False)
            return

        try:
            self._validate_serial_connection()
        except Exception as exc:
            self._set_serial_connected(False)
            self.messagebox.showerror("Erro na serial", str(exc))
            return

        self._set_serial_connected(True)

    def _validate_serial_connection(self) -> None:
        serial = import_serial()
        port = serial.Serial(
            port=self.serial_port.get().strip(),
            baudrate=parse_int(self.baudrate.get()),
            bytesize=parse_int(self.bytesize.get()),
            parity=self.parity.get(),
            stopbits=float(self.stopbits.get()),
            timeout=0.2,
            write_timeout=0.2,
        )
        port.close()

    def _set_serial_connected(self, connected: bool) -> None:
        if hasattr(self, "serial_connected"):
            self.serial_connected.set(connected)

        text = "● Conectado" if connected else "● Desconectado"
        color = "#137333" if connected else "#b00020"
        button_text = "Desconectar" if connected else "Conectar"

        for label in self.serial_status_labels:
            label.configure(text=text, foreground=color)
        for button in self.serial_connect_buttons:
            button.configure(text=button_text)
        self._update_send_button_state()

    def _update_send_button_state(self) -> None:
        if not hasattr(self, "send_request_button"):
            return

        if self.transport.get() == "rtu" and not self.serial_connected.get():
            self.send_request_button.configure(state="disabled")
        else:
            self.send_request_button.configure(state="normal")

    def _refresh_ports(self) -> None:
        ports = list_serial_ports()
        if ports:
            self.serial_port.set(ports[0])
        for combo in self.serial_combos:
            combo.configure(values=ports)
        self._set_serial_connected(False)

    def _master_args(self) -> SimpleNamespace:
        function = int(self.function.get().split(" ", 1)[0])
        return SimpleNamespace(
            transport=self.transport.get(),
            host=self.host.get().strip(),
            port=parse_int(self.port.get()),
            serial_port=self.serial_port.get().strip(),
            baudrate=parse_int(self.baudrate.get()),
            bytesize=parse_int(self.bytesize.get()),
            parity=self.parity.get(),
            stopbits=float(self.stopbits.get()),
            unit_id=parse_int(self.unit_id.get()),
            function=function,
            address=parse_int(self.address.get()),
            quantity=parse_int(self.quantity.get()),
            values=self.values.get(),
            timeout=float(self.timeout.get()),
            verbose=False,
        )

    def _raw_args(self) -> SimpleNamespace:
        return SimpleNamespace(
            serial_port=self.serial_port.get().strip(),
            baudrate=parse_int(self.baudrate.get()),
            bytesize=parse_int(self.bytesize.get()),
            parity=self.parity.get(),
            stopbits=float(self.stopbits.get()),
            timeout=float(self.timeout.get()),
            idle_timeout=float(self.idle_timeout.get()),
            hex=self.raw_hex.get(),
        )

    def _slave_args(self) -> SimpleNamespace:
        return SimpleNamespace(
            transport=self.transport.get(),
            host=self.host.get().strip(),
            port=parse_int(self.port.get()),
            serial_port=self.serial_port.get().strip(),
            baudrate=parse_int(self.baudrate.get()),
            bytesize=parse_int(self.bytesize.get()),
            parity=self.parity.get(),
            stopbits=float(self.stopbits.get()),
            unit_id=parse_int(self.unit_id.get()),
            size=parse_int(self.slave_size.get()),
        )

    def _sniff_args(self) -> SimpleNamespace:
        return SimpleNamespace(
            serial_port=self.serial_port.get().strip(),
            baudrate=parse_int(self.baudrate.get()),
            bytesize=parse_int(self.bytesize.get()),
            parity=self.parity.get(),
            stopbits=float(self.stopbits.get()),
            idle_timeout=float(self.idle_timeout.get()),
        )

    def run_master_gui(self) -> None:
        try:
            args = self._master_args()
        except Exception as exc:
            self.messagebox.showerror("Entrada invalida", str(exc))
            return
        self._append(self.log, "Executando requisicao mestre...\n")
        threading.Thread(target=self._run_master_worker, args=(args,), daemon=True).start()

    def _run_master_worker(self, args) -> None:
        try:
            exit_code, lines = execute_master_request(args)
            status = "OK" if exit_code == 0 else "ERRO"
            self.queue.put(("master", [f"[{status}]", *lines, ""]))
        except Exception as exc:
            self.queue.put(("master", [f"Erro: {exc}", ""]))

    def run_selected_request_gui(self) -> None:
        if self.request_mode.get() == "raw":
            if self.transport.get() != "rtu":
                self.messagebox.showerror("Transporte invalido", "Envio raw esta disponivel apenas para RTU.")
                return
            self.run_raw_gui()
            return
        self.run_master_gui()

    def run_raw_gui(self) -> None:
        try:
            args = self._raw_args()
        except Exception as exc:
            self.messagebox.showerror("Entrada invalida", str(exc))
            return
        self._append(self.raw_log, "Enviando frame raw...\n")
        threading.Thread(target=self._run_raw_worker, args=(args,), daemon=True).start()

    def _run_raw_worker(self, args) -> None:
        try:
            exit_code, lines = exchange_raw(args)
            status = "OK" if exit_code == 0 else "ERRO"
            self.queue.put(("raw", [f"[{status}]", *lines, ""]))
        except Exception as exc:
            self.queue.put(("raw", [f"Erro: {exc}", ""]))

    def start_slave_gui(self) -> None:
        if self.slave_process and self.slave_process.poll() is None:
            self._append(self.slave_log, "Servidor escravo ja esta em execucao.\n")
            return
        try:
            args = self._slave_args()
        except Exception as exc:
            self.messagebox.showerror("Entrada invalida", str(exc))
            return

        command = self._slave_command(args)
        try:
            self.slave_process = subprocess.Popen(
                command,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                bufsize=1,
            )
        except Exception as exc:
            self.messagebox.showerror("Erro ao iniciar", str(exc))
            return

        self._append(self.slave_log, "Iniciando servidor escravo...\n")
        threading.Thread(target=self._read_slave_output, args=(self.slave_process,), daemon=True).start()

    def _slave_command(self, args) -> list[str]:
        command = [
            sys.executable,
            "-u",
            __file__,
            "slave",
            "--transport",
            args.transport,
            "--unit-id",
            str(args.unit_id),
            "--size",
            str(args.size),
        ]
        if args.transport == "tcp":
            command.extend(["--host", args.host, "--port", str(args.port)])
        else:
            command.extend(
                [
                    "--serial-port",
                    args.serial_port,
                    "--baudrate",
                    str(args.baudrate),
                    "--bytesize",
                    str(args.bytesize),
                    "--parity",
                    args.parity,
                    "--stopbits",
                    str(args.stopbits),
                ]
            )
        return command

    def _read_slave_output(self, process: subprocess.Popen[str]) -> None:
        try:
            if process.stdout is not None:
                for line in process.stdout:
                    self.queue.put(("slave", [line.rstrip()]))
        finally:
            exit_code = process.wait()
            if self.slave_process is process:
                self.slave_process = None
            self.queue.put(("slave", [f"Servidor escravo encerrado. Codigo={exit_code}", ""]))

    def stop_slave_gui(self) -> None:
        process = self.slave_process
        if process is None or process.poll() is not None:
            self._append(self.slave_log, "Servidor escravo nao esta em execucao.\n")
            return

        self._append(self.slave_log, "Encerrando servidor escravo...\n")
        process.terminate()
        threading.Thread(target=self._kill_slave_if_needed, args=(process,), daemon=True).start()

    def _kill_slave_if_needed(self, process: subprocess.Popen[str]) -> None:
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()

    def start_sniff_gui(self) -> None:
        if self.sniff_thread and self.sniff_thread.is_alive():
            return
        try:
            args = self._sniff_args()
        except Exception as exc:
            self.messagebox.showerror("Entrada invalida", str(exc))
            return
        self.sniff_stop.clear()
        self._append(self.sniff_log, "Captura iniciada.\n")
        self.sniff_thread = threading.Thread(target=self._sniff_worker, args=(args,), daemon=True)
        self.sniff_thread.start()

    def stop_sniff_gui(self) -> None:
        self.sniff_stop.set()
        self._append(self.sniff_log, "Parando captura...\n")

    def _sniff_worker(self, args) -> None:
        try:
            serial = import_serial()
            port = serial.Serial(
                port=args.serial_port,
                baudrate=args.baudrate,
                bytesize=args.bytesize,
                parity=args.parity,
                stopbits=args.stopbits,
                timeout=0.02,
            )
            self.queue.put(("sniff", [f"Escutando {args.serial_port} {args.baudrate},{args.bytesize},{args.parity},{args.stopbits}", ""]))
            buffer = bytearray()
            last_byte_at: float | None = None
            try:
                while not self.sniff_stop.is_set():
                    data = port.read(256)
                    now = time.monotonic()
                    if data:
                        buffer.extend(data)
                        last_byte_at = now
                        continue
                    if buffer and last_byte_at is not None and now - last_byte_at >= args.idle_timeout:
                        lines: list[str] = []
                        for raw_frame in split_rtu_frames(buffer, args.idle_timeout):
                            lines.extend(format_rtu_frame(raw_frame))
                        lines.append("")
                        self.queue.put(("sniff", lines))
                        last_byte_at = None
                if buffer:
                    self.queue.put(("sniff", [*format_rtu_frame(bytes(buffer)), ""]))
            finally:
                port.close()
            self.queue.put(("sniff", ["Captura encerrada.", ""]))
        except Exception as exc:
            self.queue.put(("sniff", [f"Erro: {exc}", ""]))

    def clear_log(self, widget) -> None:
        widget.delete("1.0", self.tk.END)

    def _drain_queue(self) -> None:
        while True:
            try:
                target, lines = self.queue.get_nowait()
            except queue.Empty:
                break
            widget = {
                "master": self.log,
                "slave": self.slave_log,
                "raw": self.raw_log,
                "sniff": self.sniff_log,
            }[target]
            self._append(widget, "\n".join(lines) + "\n")
        self.root.after(100, self._drain_queue)

    def _append(self, widget, text: str) -> None:
        widget.insert(self.tk.END, text)
        widget.see(self.tk.END)

    def close(self) -> None:
        self.sniff_stop.set()
        if self.slave_process and self.slave_process.poll() is None:
            self.slave_process.terminate()
        self.root.destroy()


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Ferramenta de teste Modbus com modos mestre, escravo e sniffing RTU."
    )
    subparsers = parser.add_subparsers(dest="mode", required=True)

    gui = subparsers.add_parser("gui", help="Abre a interface grafica")
    gui.set_defaults(handler=lambda args: launch_gui())

    master = subparsers.add_parser("master", help="Envia requisicoes Modbus")
    add_transport_args(master, default_transport="rtu")
    master.add_argument("--unit-id", type=parse_int, default=1)
    master.add_argument("--function", type=parse_int, choices=sorted(FUNCTION_NAMES), required=True)
    master.add_argument("--address", type=parse_int, default=0)
    master.add_argument("--quantity", type=parse_int, default=1)
    master.add_argument(
        "--values",
        help="Valores separados por virgula. Ex.: 1 ou 10,20,30 ou 0x1234,0xABCD",
    )
    master.add_argument("--timeout", type=float, default=2.0)
    master.add_argument("--verbose", action="store_true", help="Mostra logs detalhados da comunicacao.")
    master.set_defaults(handler=run_master)

    slave = subparsers.add_parser("slave", help="Inicia um servidor Modbus escravo")
    add_transport_args(slave, default_transport="tcp")
    slave.add_argument("--unit-id", type=parse_int, default=1)
    slave.add_argument("--size", type=int, default=10000)
    slave.set_defaults(handler=run_slave)

    sniff = subparsers.add_parser("sniff", help="Captura e decodifica quadros Modbus RTU")
    sniff.add_argument("--serial-port", required=True)
    sniff.add_argument("--baudrate", type=int, default=9600)
    sniff.add_argument("--bytesize", type=int, choices=(5, 6, 7, 8), default=8)
    sniff.add_argument("--parity", choices=("N", "E", "O", "M", "S"), default="N")
    sniff.add_argument("--stopbits", type=float, choices=(1, 1.5, 2), default=1)
    sniff.add_argument(
        "--idle-timeout",
        type=float,
        default=0.05,
        help="Intervalo sem bytes usado para fechar um quadro RTU.",
    )
    sniff.set_defaults(handler=run_sniff)

    raw = subparsers.add_parser("raw", help="Envia bytes RTU exatos e mostra a resposta bruta")
    raw.add_argument("--serial-port", required=True)
    raw.add_argument("--baudrate", type=int, default=9600)
    raw.add_argument("--bytesize", type=int, choices=(5, 6, 7, 8), default=8)
    raw.add_argument("--parity", choices=("N", "E", "O", "M", "S"), default="N")
    raw.add_argument("--stopbits", type=float, choices=(1, 1.5, 2), default=1)
    raw.add_argument("--timeout", type=float, default=3.0)
    raw.add_argument("--idle-timeout", type=float, default=0.05)
    raw.add_argument("--hex", required=True, help="Bytes a enviar. Ex.: \"01 04 00 00 00 28 F0 14\"")
    raw.set_defaults(handler=run_raw)

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    if argv is None:
        argv = sys.argv[1:]
    if not argv:
        try:
            return launch_gui()
        except UserError as exc:
            print(f"Erro: {exc}", file=sys.stderr)
            return 2

    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return args.handler(args)
    except UserError as exc:
        parser.exit(2, f"Erro: {exc}\n")


if __name__ == "__main__":
    sys.exit(main())
