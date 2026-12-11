from flask import Blueprint, Response, jsonify, render_template, request
from config import CAM_HEIGHT, CAM_WIDTH, LLM_URL, MOUSE_DEVICE, VLM_IMG_SIZE


def build_blueprint(camera, classifier, state) -> Blueprint:
    bp = Blueprint("web", __name__)

    @bp.route("/", methods=["GET"])
    def index():
        return render_template("index.html")

    @bp.route("/health", methods=["GET"])
    def api_health():
        status = state.get_status()
        return jsonify(
            {
                "status": "ok",
                "llm_url": LLM_URL,
                "active_camera_index": camera.active_index,
                "camera_resolution": f"{CAM_WIDTH}x{CAM_HEIGHT}",
                "vlm_size": VLM_IMG_SIZE,
                "continuous_enabled": status.get("continuous_enabled", False),
                "mouse_device": MOUSE_DEVICE or "auto",
                "mouse_connected": status.get("mouse_connected", False),
                "sensitivity_pct": status.get("sensitivity_pct", 50),
                "motion_threshold": status.get("motion_threshold", 1.0),
                "stabilization_delay_sec": status.get("stabilization_delay_sec", 0.55),
            }
        )

    @bp.route("/api/status", methods=["GET"])
    def api_status():
        return jsonify(state.get_status())

    @bp.route("/api/continuous", methods=["POST"])
    def api_continuous():
        payload = request.get_json(silent=True) or {}
        enabled = payload.get("enabled") if "enabled" in payload else None
        current = state.set_continuous(enabled)
        print(f"[Web] Disparo automatico por mouse alterado para: {current}", flush=True)
        return jsonify({"continuous_enabled": current})

    @bp.route("/snapshot", methods=["GET"])
    def api_snapshot():
        frame_bytes = camera.get_latest_jpeg()
        if frame_bytes is None:
            return jsonify({"error": "Camera indisponivel"}), 503
        return Response(
            frame_bytes,
            mimetype="image/jpeg",
            headers={"Cache-Control": "no-store, no-cache, must-revalidate, max-age=0"},
        )

    @bp.route("/classify-camera", methods=["POST"])
    def api_classify_camera():
        result = classifier.classify(source="web-camera")
        return jsonify(result)

    @bp.route("/classify", methods=["POST"])
    def api_classify():
        data = request.get_json(force=True)
        result = classifier.classify(
            image_b64=data.get("image_base64"),
            source="web-upload",
        )
        return jsonify(result)

    return bp

