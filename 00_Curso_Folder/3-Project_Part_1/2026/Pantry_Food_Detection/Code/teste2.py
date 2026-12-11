from flask import Flask, Response, render_template_string, request, jsonify
from picamera2 import Picamera2
import io
import threading
import time
import os
import signal
from PIL import Image
from ultralytics import YOLO

app = Flask(__name__)

# Variáveis globais
picam2 = None
frame_bytes = None
frame_lock = threading.Lock()
is_detecting = False
confidence_threshold = 0.5
model_path = "./models/best4.pt"
model = None
latest_counts = {}
detections_lock = threading.Lock()

def initialize_camera():
    global picam2
    picam2 = Picamera2()
    config = picam2.create_preview_configuration(main={"size": (640, 480)})
    picam2.configure(config)
    picam2.start()
    time.sleep(2)  # Tempo de aquecimento da câmera

def load_model():
    global model
    if model is None:
        model = YOLO(model_path, task="detect", verbose=False)
    return model

def camera_and_detection_worker():
    global frame_bytes, latest_counts, is_detecting
    yolo_model = load_model()

    while True:
        try:
            # Captura de frame diretamente como array para evitar travamentos
            frame_rgb = picam2.capture_array()

            if is_detecting:
                # Inferência do modelo treinado com as 29 classes
                results = yolo_model.predict(
                    source=frame_rgb,
                    imgsz=320,
                    conf=confidence_threshold,
                    save=False,
                    verbose=False
                )
                result = results[0]

                # Algoritmo de contagem de cada objeto detectado
                current_counts = {}
                for box in result.boxes:
                    cls_id = int(box.cls[0].item())
                    class_name = yolo_model.names[cls_id]
                    current_counts[class_name] = current_counts.get(class_name, 0) + 1

                with detections_lock:
                    latest_counts = current_counts

                # Renderiza bounding boxes e prepara imagem JPEG
                im_bgr = result.plot()
                img_out = Image.fromarray(im_bgr[..., ::-1]).convert('RGB')
            else:
                img_out = Image.fromarray(frame_rgb).convert('RGB')
                with detections_lock:
                    latest_counts = {}

            out_stream = io.BytesIO()
            img_out.save(out_stream, format='JPEG', quality=70)
            
            with frame_lock:
                frame_bytes = out_stream.getvalue()

        except Exception as e:
            print(f"Erro no worker de detecção: {e}")

        time.sleep(0.1)

def generate_frames():
    while True:
        with frame_lock:
            if frame_bytes is not None:
                yield (b'--frame\r\n'
                       b'Content-Type: image/jpeg\r\n\r\n' + frame_bytes + b'\r\n')
        time.sleep(0.03)

@app.route('/')
def index():
    return render_template_string('''
        <!DOCTYPE html>
        <html>
        <head>
            <title>Detecção de Produtos - YOLO</title>
            <script src="https://code.jquery.com/jquery-3.6.0.min.js"></script>
            <script src="https://cdn.jsdelivr.net/npm/chart.js"></script>
            <style> 
                body { font-family: sans-serif; text-align: center; background-color: #f4f4f9; padding-top: 20px;} 
                .container { display: flex; justify-content: center; gap: 20px; flex-wrap: wrap; margin-top: 20px;}
                .video-box, .chart-box { background: white; padding: 15px; border-radius: 8px; box-shadow: 0 4px 8px rgba(0,0,0,0.1); }
                canvas { max-width: 500px; max-height: 350px; }
                #summary-text { font-size: 1.25rem; font-weight: bold; color: #2c3e50; min-height: 2em; padding: 10px; }
            </style>
            <script>
                let chart;
                let activeClasses = new Set();
                const maxDataPoints = 20;

                function initChart() {
                    const ctx = document.getElementById('countChart').getContext('2d');
                    chart = new Chart(ctx, {
                        type: 'line',
                        data: { labels: [], datasets: [] },
                        options: { 
                            responsive: true, 
                            animation: false, 
                            scales: { y: { beginAtZero: true, suggestedMax: 5, ticks: { stepSize: 1 } } },
                            plugins: { title: { display: true, text: 'Contagem de Produtos ao Longo do Tempo' } }
                        }
                    });
                }

                function startDetection() {
                    $.post('/start');
                    $('#startBtn').prop('disabled', true);
                    $('#stopBtn').prop('disabled', false);
                }

                function stopDetection() {
                    $.post('/stop');
                    $('#startBtn').prop('disabled', false);
                    $('#stopBtn').prop('disabled', true);
                }

                function updateConfidence() {
                    var confidence = $('#confidence').val();
                    $.post('/update_confidence', {confidence: confidence});
                }

                function updateDetections() {
                    $.get('/get_counts', function(data) {
                        const now = new Date().toLocaleTimeString();
                        const items = Object.entries(data);

                        // Formatação da frase com as quantidades (Ex: "3 Toilet Paper e 1 Coffee")
                        if (items.length === 0) {
                            $('#summary-text').text("Nenhum objeto detectado");
                        } else {
                            const formattedItems = items.map(([cls, count]) => `${count} ${cls}`);
                            let text = "";
                            if (formattedItems.length === 1) {
                                text = formattedItems[0];
                            } else {
                                const lastItem = formattedItems.pop();
                                text = `${formattedItems.join(', ')} e ${lastItem}`;
                            }
                            $('#summary-text').text(text);
                        }

                        // Atualização das curvas no gráfico temporal
                        chart.data.labels.push(now);
                        if (chart.data.labels.length > maxDataPoints) {
                            chart.data.labels.shift();
                        }

                        items.forEach(([cls, count]) => activeClasses.add(cls));

                        activeClasses.forEach(cls => {
                            let dataset = chart.data.datasets.find(d => d.label === cls);
                            if (!dataset) {
                                const color = `hsl(${Math.random() * 360}, 70%, 50%)`;
                                dataset = { 
                                    label: cls, 
                                    data: Array(chart.data.labels.length - 1).fill(0), 
                                    borderColor: color, 
                                    tension: 0.3 
                                };
                                chart.data.datasets.push(dataset);
                            }
                            
                            dataset.data.push(data[cls] || 0);
                            
                            if (dataset.data.length > maxDataPoints) {
                                dataset.data.shift();
                            }
                        });

                        chart.update();
                    });
                }

                function closeApp() {
                    if (confirm('Deseja realmente desligar o servidor?')) {
                        $.ajax({
                            url: '/close', type: 'POST',
                            headers: { 'X-Requested-With': 'XMLHttpRequest' },
                            success: function(data) { alert(data); window.close(); },
                            error: function() { alert('Servidor desligado.'); window.close(); }
                        });
                    }
                }

                $(document).ready(function() {
                    initChart();
                    setInterval(updateDetections, 1000);
                });
            </script>
        </head>
        <body>
            <h1>Detecção e Contagem de Produtos (best_project.pt)</h1>
            
            <div>
                <button id="startBtn" onclick="startDetection()">Iniciar Detecção</button>
                <button id="stopBtn" onclick="stopDetection()" disabled>Parar Detecção</button>
                <button onclick="closeApp()">Fechar App</button>
                <br><br>
                <label for="confidence">Threshold de Confiança:</label>
                <input type="number" id="confidence" min="0.1" max="1.0" step="0.1" value="0.5" onchange="updateConfidence()">
            </div>

            <div class="container">
                <div class="video-box">
                    <img src="{{ url_for('video_feed') }}" width="640" height="480" style="border: 2px solid black; border-radius: 8px;" />
                    <h3>Objetos na tela:</h3>
                    <div id="summary-text">Aguardando início...</div>
                </div>
                
                <div class="chart-box">
                    <canvas id="countChart"></canvas>
                </div>
            </div>
        </body>
        </html>
    ''')

@app.route('/video_feed')
def video_feed():
    return Response(generate_frames(), mimetype='multipart/x-mixed-replace; boundary=frame')

@app.route('/start', methods=['POST'])
def start_detection():
    global is_detecting
    is_detecting = True
    return '', 204

@app.route('/stop', methods=['POST'])
def stop_detection():
    global is_detecting
    is_detecting = False
    return '', 204

@app.route('/update_confidence', methods=['POST'])
def update_confidence():
    global confidence_threshold
    confidence_threshold = float(request.form['confidence'])
    return '', 204

@app.route('/get_counts')
def get_counts():
    global latest_counts
    if not is_detecting: return jsonify({})
    with detections_lock:
        return jsonify(latest_counts)

@app.route('/close', methods=['POST'])
def close_app():
    global is_detecting
    is_detecting = False
    cleanup()
    if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
        def shutdown(): os.kill(os.getpid(), signal.SIGINT)
        threading.Thread(target=shutdown).start()
        return 'Servidor desligando...', 200
    return 'Página recarregada', 200

def cleanup():
    global picam2, is_detecting
    is_detecting = False
    if picam2: picam2.stop()

if __name__ == '__main__':
    try:
        initialize_camera()
        threading.Thread(target=camera_and_detection_worker, daemon=True).start()
        app.run(host='0.0.0.0', port=5000, threaded=True)
    except KeyboardInterrupt:
        pass
    finally:
        cleanup()
