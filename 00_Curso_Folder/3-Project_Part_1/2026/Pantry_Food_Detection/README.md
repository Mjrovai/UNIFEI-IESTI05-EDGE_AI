> **IESTI05 – Edge AI Engineering (UNIFEI), 2026.2 · Projeto Final, Parte 1**
>
> - **Autor:** Júlio López de Azevedo (projeto individual)
> - **Professor:** Marcelo José Rovai
> - **Vídeo:** _não entregue_
> - **Relatório:** [Report/Pantry_Food_Detection_Report.pdf](Report/Pantry_Food_Detection_Report.pdf)
> - **Dataset (Roboflow):** https://app.roboflow.com/julio-lopez-de-azevedo/pantry-food-detection/1
> - **Código:** pasta [Code/](Code/). Os comandos e caminhos abaixo são relativos a ela.

---

# Pantry Food Detection

Detecção em tempo real, na Raspberry Pi, dos alimentos guardados na despensa de uma república estudantil, com a contagem de cada item, para ajudar na conferência do estoque antes das compras. O aluno não entregou README; esta descrição resume o relatório.

## Conteúdo

- `Code/teste2.py`: aplicação Flask com Picamera2 e YOLO (Ultralytics), com vídeo ao vivo, caixas de detecção e contagem por classe.
- `Code/models/best4.pt`: modelo YOLO treinado, carregado pela aplicação como `./models/best4.pt`.

Para executar, a partir de `Code/` na Raspberry Pi com câmera, Flask, Picamera2, Pillow e Ultralytics instalados:

```bash
python3 teste2.py
```
