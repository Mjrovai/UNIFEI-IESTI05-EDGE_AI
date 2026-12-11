# Roteiro de gravação — 8 minutos, um take

Versão alinhada com o sistema **como ele está rodando agora**:

- perfil mínimo (sem dashboard/HTTP): a evidência vem do **log** e do **CSV**
- sensor AHT20 + BMP280 nos pinos **SDA/SCL dedicados** (A4/A5 não respondem nesta placa)
- LEDs: **D5 verde = bomba · D6 âmbar = ventoinha · D9 vermelho = luz**
- modelo: `decisao[periodico/llm] ... (~35 s)` e, quando erra, `decisao[periodico/fallback] optimal`

**Regra única:** um take contínuo, sem parar. Errou? Narre e siga. A edição corta depois.

---

## Antes de gravar (10 min)

- [ ] Celular em tripé, horizontal, 1080p, luz na frente do rosto.
- [ ] Um terminal aberto e visível com o log correndo:

```bash
cd ~/ArduinoApps/verdant_greenhouse
arduino-app-cli app logs ~/ArduinoApps/verdant_greenhouse | grep -E "decisao|bruta"
```

- [ ] Segundo terminal (opcional, para mostrar o CSV):

```bash
tail -f ~/ArduinoApps/verdant_greenhouse/data/decisions.jsonl 2>/dev/null \
  || tail -f /tmp/verdant_telemetry.csv
```

- [ ] `sudo -v` já rodado, para o `systemctl stop` não pedir senha na câmera.
- [ ] Secador (frio e quente), copo opaco, borrifador e planta à mão.
- [ ] Celular no silencioso; notificações do PC desligadas.

---

## Bloco 1 — 0:00–1:00 · Quem e o quê

> "Meu nome é [NOME], matrícula [MATRÍCULA]. Isto é o Verdant: uma estufa inteligente que
> roda inteira no Arduino UNO Q, sem nuvem. O problema: controlador de estufa usa limiar
> fixo e não explica nada — e umidade sozinha não diz nada. A 30 graus, 70 % de umidade é ar
> seco; a 20 graus, o mesmo 70 % é confortável. O número que importa é o VPD, que combina
> temperatura e umidade. É por VPD que este sistema decide."

## Bloco 2 — 1:00–2:30 · Hardware e arquitetura

Close em cada peça, na ordem:

1. **Sensor no espeto:** "AHT20 mede temperatura e umidade em 0x38; BMP280 mede temperatura e pressão em 0x76. Os dois no mesmo I2C, ligados nos pinos SDA e SCL dedicados da placa. A altura não é decorativa: é a zona da copa, onde a planta transpira."
2. **Os três LEDs:** "verde é a bomba, âmbar a ventoinha, vermelho a luz de cultivo. Atuador simulado por LED, como o enunciado permite."
3. **Botão e matriz:** "toque curto pede uma decisão na hora; toque longo entra em modo local, onde só o microcontrolador decide. A matriz mostra o estado e a animação de pensando."

> "Dois cérebros: o MCU lê os sensores a cada dois segundos e controla os atuadores; o MPU,
> que roda Debian, pensa. Eles conversam por Bridge RPC. Essa separação não é estética — é o
> que faz a estufa continuar viva quando o Linux reinicia."

## Bloco 3 — 2:30–6:30 · Demo ao vivo

### 3a. Estado atual (40 s)

Aponte para a linha de telemetria no terminal:

```
telemetria bruta #1: t_aht=26.14 rh_aht=70.49 t_bmp=26.26 p_hpa=922.96
                     i2c_dispositivos=2.0 i2c_primeiro_endereco=56.0 fault=0.0
```

> "Vinte e seis graus, setenta por cento de umidade. A pressão de novecentos e vinte e dois
> hectopascais é a pressão de Itajubá a oitocentos e cinquenta metros. Dois dispositivos no
> barramento, o primeiro em 0x38: sensor e barômetro respondendo."

### 3b. A decisão do modelo (1 min 30)

Deixe chegar a próxima linha:

```
decisao[periodico/llm] dry_air alert bomba=0min fan=0% luz=80% (35.2s)
```

> "Olha o que o modelo devolveu: diagnóstico, severidade, bomba, ventoinha, luz, e uma frase
> em português. Trinta e cinco segundos para dez campos. E repara no caminho: o modelo propõe,
> a validação confere campo por campo, o sanitizador corta no orçamento de vinte minutos de
> bomba por hora, e só então o comando desce para o microcontrolador. Eu não confio no modelo —
> eu uso o modelo."

### 3c. Atuação ao vivo (1 min)

- Secador **quente** a 25 cm do sensor, 30 s → temperatura sobe → **âmbar acende**.
  > "Acima de trinta graus a ventoinha arma. E se passar de trinta e quatro, o sanitizador
  > força cem por cento mesmo que o modelo tenha dito para desligar."
- Secador **frio** (ou sopro) → umidade cai, VPD sobe → **verde acende**.
  > "Ar seco: o VPD sobe e a bomba é acionada. O orçamento de água é o que impede o modelo de
  > mandar regar por vinte minutos seguidos."

### 3d. A falha (1 min 30)

```bash
sudo systemctl stop llama-server
```

> "Agora eu mato o servidor do modelo. Olha a próxima decisão."

```
decisao[periodico/fallback] optimal watch bomba=0min fan=0% luz=80% (1.6s)
```

> "Em vez de erro, o determinístico assume: regras com histerese de três amostras. Levou um
> vírgula seis segundo em vez de trinta e cinco. A estufa não parou. E se o MPU inteiro cair,
> o MCU tem a própria política e assume depois de trinta segundos."

Religue o servidor no fim da cena:

```bash
sudo systemctl start llama-server
```

## Bloco 4 — 6:30–8:00 · Código e fecho

Abra só dois arquivos:

1. `python/agronomy.py` → `vapor_pressure_deficit_kpa`
   > "O núcleo agronômico é uma função pura, testada sem hardware: duzentos e trinta testes."
2. `python/policy.py` → `sanitize`
   > "E este é o funil por onde todo comando passa, inclusive os do modelo. Limite de água,
   > inibição sob falha de sensor, override térmico. O modelo nunca é a última palavra."

Fecho:

> "O que está pronto: sensores reais, firmware, decisão validada, fallback em três camadas,
> duzentos e trinta testes, tudo rodando local. O que ficou pelo caminho: descobri na bancada
> que o I2C desta placa não está em A4/A5 como no UNO clássico — foi para os pinos dedicados,
> e o firmware agora detecta o barramento sozinho; e o container do App Lab não alcança o
> servidor do modelo pelo loopback, então o cliente procura o endpoint em quatro endereços.
> Aprendi que o problema difícil em GenAI no edge não é rodar o modelo: é decidir o que fazer
> quando ele erra."

---

## Plano B por bloco

| Se… | Faça |
|---|---|
| a próxima decisão demorar mais de 90 s | narre a telemetria e passe para a atuação; mostre a decisão no fim |
| `llm` não aparecer | mostre `fallback` e conte como falha real do modelo — vale nota |
| o LED azul/vermelho não acender | ignore; mostre âmbar e verde com o secador |
| o sensor cair no meio | reinicie o app e mostre o glitch como "a terceira camada de defesa" |
| faltarem 20 min para o prazo | grave só Bloco 1 + 3a + 3b + fecho. Dá 5 minutos. |

## Pós-produção (30 min)

1. Cortar início/fim e as esperas longas (acelerar 4× com etiqueta "tempo real: 35 s").
2. Duas cartelas: nome; "o que roda onde" (MPU/MCU).
3. Legendas automáticas, corrigindo VPD, AHT20, BMP280, Bridge, MPU, MCU.
4. Exportar `verdant_greenhouse/docs/Team_1_Demo_Video.mp4`, 1080p, 10–15 min.
