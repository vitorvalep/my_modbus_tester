#!/usr/bin/env python3
"""Modbus test utility with master, slave and RTU sniffing modes."""

from __future__ import annotations

import argparse
import logging
import platform
import sys
import time
from dataclasses import dataclass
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

        print_master_result(args, result)
        return 1 if is_error_response(result) else 0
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
    print(f"Unidade: {args.unit_id}")
    print(f"Funcao: {args.function} - {FUNCTION_NAMES.get(args.function, 'Desconhecida')}")
    print(f"Endereco inicial: {args.address}")

    if result is None:
        print("Resposta: sem resposta")
        return
    if hasattr(result, "isError") and result.isError():
        print(f"Erro Modbus: {result}")
        return

    if hasattr(result, "registers"):
        print(f"Registradores: {result.registers}")
    elif hasattr(result, "bits"):
        print(f"Bits: {result.bits[: args.quantity]}")
    else:
        print(f"Resposta: {result}")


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

    return ModbusSequentialDataBlock, ModbusServerContext, DeviceContext, StartTcpServer, StartSerialServer


def run_slave(args) -> int:
    (
        ModbusSequentialDataBlock,
        ModbusServerContext,
        DeviceContext,
        StartTcpServer,
        StartSerialServer,
    ) = import_pymodbus_server()

    store = DeviceContext(
        di=ModbusSequentialDataBlock(0, [0] * args.size),
        co=ModbusSequentialDataBlock(0, [0] * args.size),
        hr=ModbusSequentialDataBlock(0, [0] * args.size),
        ir=ModbusSequentialDataBlock(0, [0] * args.size),
    )

    try:
        context = ModbusServerContext(devices={args.unit_id: store}, single=False)
    except TypeError:
        context = ModbusServerContext(slaves={args.unit_id: store}, single=False)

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
    frame = parse_rtu_frame(raw_frame)
    print("-" * 72)
    print(f"RAW: {raw_frame.hex(' ').upper()}")

    if len(frame.payload) < 2:
        print("Quadro curto demais para decodificar.")
        return

    unit_id = frame.payload[0]
    function = frame.payload[1]
    print(f"ID={unit_id} Funcao={function} ({FUNCTION_NAMES.get(function, 'Desconhecida')})")
    if frame.received_crc is None or frame.calculated_crc is None:
        print("CRC=ausente ou incompleto")
    else:
        print(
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
        print(decoded)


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


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Ferramenta de teste Modbus com modos mestre, escravo e sniffing RTU."
    )
    subparsers = parser.add_subparsers(dest="mode", required=True)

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
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return args.handler(args)
    except UserError as exc:
        parser.exit(2, f"Erro: {exc}\n")


if __name__ == "__main__":
    sys.exit(main())
