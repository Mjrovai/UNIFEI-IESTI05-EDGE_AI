# VPD, ponto de orvalho e pressao - como interpretar

## O que e VPD
VPD (deficit de pressao de vapor) e a diferenca entre a pressao de vapor saturado
na temperatura do ar e a pressao de vapor real. Formula usada neste sistema:
es = 0,6108 * exp(17,27 * T / (T + 237,3)) em kPa, ea = es * UR / 100,
VPD = es - ea. Ele une temperatura e umidade em um numero que descreve a
demanda atmosferica.

## Leitura pratica do VPD
VPD entre 0,4 e 0,8 kPa: faixa confortavel para a maioria das hortalicas.
VPD acima de 1,5 kPa: ar muito seco, transpiracao descontrolada, risco de
fechamento de estomatos ao meio-dia. VPD abaixo de 0,2 kPa: ar saturado,
transpiracao nula e condensacao nas folhas; e a condicao que mais favorece
fungos. Nessa situacao, ventilar e mais util do que irrigar.

## Ponto de orvalho
O ponto de orvalho e a temperatura em que o ar satura. Se o ponto de orvalho fica
a menos de 2 C da temperatura do ar, a condensacao nas folhas e provavel durante a
noite. Esse e o gatilho tipico de mildio e de doencas bacterianas.

## Tendencia barometrica
Queda de pressao de 1 hPa ou mais em uma a tres horas costuma preceder tempo
instavel e aumento de umidade; subida indica tempo mais seco e estabilidade. O
BMP280 neste sistema mede a pressao absoluta; o que importa para o alerta e a
variacao, nao o valor absoluto.

## Erro comum
Ajustar irrigacao olhando apenas a umidade relativa. Com 70 % de umidade a 30 C o
VPD e de 1,27 kPa (ar seco) enquanto a 20 C o mesmo 70 % da 0,70 kPa (confortavel).
Mesma UR, demandas completamente diferentes.
