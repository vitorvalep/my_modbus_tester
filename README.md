# Modbus Tester

Ferramenta Python para testes Modbus em modo mestre, escravo, sniffing RTU e envio raw.

## Instalacao

Windows:

```powershell
py -m pip install -r requirements.txt
```

Linux:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
chmod +x ./modbus_tester.py
```

Opcionalmente, instale como comando `modbus-tester`:

```bash
python -m pip install -e .
modbus-tester --help
```

No Linux, talvez seja necessario liberar acesso a serial:

```bash
sudo usermod -aG dialout "$USER"
```

Depois faca logout/login para o grupo novo ser aplicado.

## Modo mestre

Leitura de 10 holding registers via RTU no Windows:

```powershell
py .\modbus_tester.py master --transport rtu --serial-port COM3 --baudrate 9600 --unit-id 1 --function 3 --address 0 --quantity 10
```

Leitura de input registers via RTU no Linux:

```bash
./modbus_tester.py master --transport rtu --serial-port /dev/ttyUSB0 --baudrate 9600 --bytesize 8 --parity N --stopbits 1 --unit-id 1 --function 4 --address 0 --quantity 40 --timeout 3 --verbose
```

Equivalente ao Modbus Flex Getter do Node-RED com `fc=4`, `unitid=1`, `address=0` e `quantity=40`:

```powershell
py .\modbus_tester.py master --transport rtu --serial-port COM8 --baudrate 9600 --bytesize 8 --parity N --stopbits 1 --unit-id 1 --function 4 --address 0 --quantity 40 --timeout 3 --verbose
```

Escrita de registradores via RTU:

```powershell
py .\modbus_tester.py master --transport rtu --serial-port COM3 --unit-id 1 --function 16 --address 100 --values 10,20,30
```

Leitura via Modbus TCP:

```powershell
py .\modbus_tester.py master --transport tcp --host 192.168.0.10 --port 502 --unit-id 1 --function 3 --address 0 --quantity 4
```

Funcoes suportadas no mestre:

- `1`: Read Coils
- `2`: Read Discrete Inputs
- `3`: Read Holding Registers
- `4`: Read Input Registers
- `5`: Write Single Coil
- `6`: Write Single Register
- `15`: Write Multiple Coils
- `16`: Write Multiple Registers

## Modo escravo

Servidor Modbus TCP local:

```bash
./modbus_tester.py slave --transport tcp --host 0.0.0.0 --port 5020 --unit-id 1
```

Servidor Modbus RTU:

```bash
./modbus_tester.py slave --transport rtu --serial-port /dev/ttyUSB0 --baudrate 9600 --unit-id 1
```

## Sniffing RTU

Windows:

```powershell
py .\modbus_tester.py sniff --serial-port COM8 --baudrate 9600 --parity N --stopbits 1
```

Linux:

```bash
./modbus_tester.py sniff --serial-port /dev/ttyUSB0 --baudrate 9600 --parity N --stopbits 1
```

O sniffing le bytes da porta serial, separa quadros por tempo ocioso, valida CRC Modbus RTU e tenta decodificar funcoes comuns. Para escutar uma rede RS-485 real, use um adaptador conectado em paralelo ao barramento, sem transmitir.

## Envio raw

Envia exatamente o frame `01 04 00 00 00 28 F0 14`:

```bash
./modbus_tester.py raw --serial-port /dev/ttyUSB0 --baudrate 9600 --bytesize 8 --parity N --stopbits 1 --timeout 3 --hex "01 04 00 00 00 28 F0 14"
```
