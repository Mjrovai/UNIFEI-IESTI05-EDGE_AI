# Narração do vídeo — texto corrido para ler

Fala natural, sem frase de efeito. 40 a 60 segundos por slide; nos slides de
vídeo, comece a falar depois que o clipe entrar.

---

## Slide 1 — Capa

> "Meu nome é Melissa Silvano Pereira, matrícula 2024005294. O projeto se chama
> Verdant e é uma estufa inteligente que roda inteira no Arduino UNO Q, com o modelo
> de linguagem local, sem depender de nenhum serviço em nuvem."

## Slide 2 — O problema

> "Controlador de estufa comum trabalha com limiar fixo e não explica a decisão. O
> problema é que a umidade relativa, sozinha, não diz o que a planta está sentindo.
> A trinta graus, setenta por cento de umidade é ar seco. A vinte graus, os mesmos
> setenta por cento já são confortáveis. Por isso o sistema trabalha com VPD, que é o
> déficit de pressão de vapor: um número que combina temperatura e umidade e mostra
> a demanda hídrica real. Cada cultura tem a sua faixa, e o sistema usa a faixa da
> cultura selecionada para avaliar."

## Slide 3 — Arquitetura

> "A placa tem dois processadores. O microcontrolador lê os sensores a cada dois
> segundos, controla os três LEDs e a matriz, e mantém uma política de segurança
> própria. O processador principal, que roda Debian, calcula o VPD, monta um prompt
> curto, consulta o modelo local e valida a resposta. Os dois conversam pelo Bridge
> RPC, com um contrato só de números: oito valores de telemetria na subida e sete
> inteiros de comando na descida. O modelo é o Qwen 3.5 de zero vírgula oito bilhão
> de parâmetros, quantizado em oito bits, servido pelo llama.cpp na própria placa."

## Slide 4 — A bancada

> "Esta é a montagem. O sensor fica no espeto, a trinta e cinco centímetros do chão,
> na altura da copa, que é onde a planta transpirationa de verdade. O AHT20 mede
> temperatura e umidade no endereço zero-x-trinta-e-oito, e o BMP280 mede temperatura
> e pressão no zero-x-sete-seis. Os três LEDs são os atuadores simulados, como o
> enunciado permite: verde é a bomba, âmbar é a ventoinha e vermelho é a luz de
> cultivo. O botão tem duas funções: um toque curto pede uma decisão imediata ao
> modelo, e um toque longo coloca o sistema em modo local, em que só o
> microcontrolador decide."

## Slide 5 — A decisão do modelo

> "Aqui está uma decisão real, gravada na placa. A linha mostra a origem, o
> diagnóstico, a severidade, os minutos de bomba, a potência da ventoinha e da luz, e
> uma recomendação em português. Foram cerca de quarenta segundos para preencher dez
> campos. O caminho é sempre o mesmo: o modelo propõe os valores, a validação confere
> campo por campo, o sanitizador aplica os limites, como o orçamento de vinte minutos
> de bomba por hora, e só então o comando é enviado ao microcontrolador. Quando o
> modelo contradiz a medição, a camada agronômica corrige o diagnóstico e registra a
> divergência no log, para ficar rastreável."

## Slide 6 — O código

> "Dois trechos resumem o núcleo. O primeiro é o cálculo do VPD, uma função pura, sem
> acesso a hardware, e por isso testável de forma automática. O segundo é o
> sanitizador, que é o ponto único por onde todo comando passa: limite de água,
> bloqueio de irrigação quando há falha de sensor e prioridade da ventoinha em alerta
> de calor. Entre os dois existe a validação do JSON, que confere tipos, faixas e
> coerência entre os campos. No total são duzentos e trinta e cinco testes
> automatizados."

## Slide 7 — Quando o modelo falha

> "Nesta gravação eu desligo o servidor do modelo no meio da operação. A próxima
> decisão não é um erro: ela vem da política determinística, com regras de histerese
> de três amostras. O tempo cai de quarenta segundos para cerca de dois. A estufa
> continua operando. E existe uma terceira camada: se o processador principal parar,
> o microcontrolador percebe a ausência de comandos depois de trinta segundos e passa
> a controlar sozinho, com os mesmos limites."

## Slide 8 — Resultados

> "O que está funcionando: os dois sensores respondendo no barramento, com pressão
> coerente com a altitude de Itajubá; o firmware com drivers de I2C escritos
> diretamente, sem bibliotecas de terceiros; a decisão sendo validada antes de
> qualquer atuação; e o fallback em três camadas. Dois problemas apareceram na
> bancada e vale registrar. O primeiro: nesta placa o I2C não está nos pinos A4 e A5
> como no UNO clássico, e sim nos pinos dedicados, então o firmware passou a detectar
> o barramento no boot. O segundo: o contêiner do App Lab não alcança o servidor do
> modelo pelo endereço local, então o cliente procura o endpoint em quatro endereços
> possíveis e usa o primeiro que responde."

## Slide 9 — Fecho

> "O sistema roda local, decide com o modelo, valida a resposta e mantém três camadas
> de defesa para quando ele falha. Obrigado."

---

## Enquanto grava

- Fale devagar e termine a frase antes de avançar; o PowerPoint não corta silêncio.
- Nos slides 5, 6 e 7, o clipe começa sozinho: comece a falar junto.
- Errou? Refazer só aquele slide (**Apresentação → Gravar**) não perde os anteriores.
