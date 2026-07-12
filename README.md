# Modbus Tester

Ferramenta para testes Modbus em Windows e Linux, com interface grafica e linha de comando. Suporta modo mestre, servidor escravo, sniffing RTU e envio raw RTU.

## Executaveis

O repositorio possui um GitHub Actions que, a cada novo commit enviado ao GitHub, gera executaveis com PyInstaller para:

- Windows x64: `ModbusTester-windows-x64.zip`
- Linux x64: `ModbusTester-linux-x64.tar.gz`

Os arquivos ficam anexados a uma release automatica fixa com tag `latest-build`. A cada novo commit, os executaveis dessa mesma release sao substituidos pelos builds mais recentes.

Depois de baixar:

- Windows: extraia o `.zip` e execute `ModbusTester.exe`.
- Linux: extraia o `.tar.gz`, marque permissao de execucao se necessario e execute `./ModbusTester`.

No Linux, talvez seja necessario liberar acesso a serial:

```bash
sudo usermod -aG dialout "$USER"
```

Depois faca logout/login para o grupo novo ser aplicado.

## Execucao com Python

Windows:

```powershell
py -m pip install -r requirements.txt
py .\modbus_tester.py
```

Linux:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
chmod +x ./modbus_tester.py
./modbus_tester.py
```

Opcionalmente, instale como comando `modbus-tester`:

```bash
python -m pip install -e .
modbus-tester --help
```

## Interface grafica

Abra a interface grafica com o executavel ou, usando Python:

```bash
modbus-tester
modbus-tester gui
modbus-tester-gui
```

A interface possui abas para:

- Mestre: leitura/escrita Modbus RTU ou TCP e envio raw RTU.
- Escravo: servidor Modbus RTU ou TCP com mapa de dados configuravel.
- Sniffer RTU: captura continua de quadros RTU com validacao de CRC.

### Aba Mestre

Em `Transporte`, selecione:

- `RTU`: mostra apenas configuracoes seriais.
- `TCP`: mostra apenas `Host` e `Porta`.

Dentro de `Serial RTU`, o botao `Conectar` valida a porta serial com os parametros selecionados. Enquanto a serial estiver desconectada em modo RTU, o botao `Enviar requisicao` fica desabilitado. Ao alterar porta, baudrate, bits, paridade ou stop bits, o estado volta para `Desconectado`.

Em `Tipo de envio`, selecione:

- `Normal`: mostra o formulario Modbus com unidade, funcao, endereco, quantidade, timeout e, quando aplicavel, valores.
- `Raw RTU`: mostra o campo hexadecimal para envio de um frame RTU bruto.

O campo `Valores` aparece apenas para funcoes de escrita:

- `5 - Write Single Coil`: use `0` ou `1`.
- `6 - Write Single Register`: use um valor, por exemplo `123`.
- `15 - Write Multiple Coils`: use valores separados por virgula, por exemplo `1,0,1,1`.
- `16 - Write Multiple Registers`: use registradores separados por virgula, por exemplo `10,20,30`.

Valores em hexadecimal tambem sao aceitos, por exemplo `0x1234,0xABCD`.

Os botoes disponiveis na aba Mestre sao:

- `Enviar requisicao`: envia conforme o tipo selecionado, normal ou raw.
- `Limpar respostas`: limpa o log da aba.

### Aba Escravo

Inicia um servidor Modbus TCP ou RTU. Configure transporte, unidade e tamanho do mapa de dados, depois use `Iniciar escravo`. O botao `Parar` encerra o servidor iniciado pela interface.

### Aba Sniffer RTU

Captura bytes da porta serial, separa quadros por tempo ocioso, valida CRC Modbus RTU e tenta decodificar funcoes comuns.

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
