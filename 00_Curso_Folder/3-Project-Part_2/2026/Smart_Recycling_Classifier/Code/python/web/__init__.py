from pathlib import Path
from flask import Flask
from web.routes import build_blueprint


def create_app(camera, classifier, state) -> Flask:
    base_dir = Path(__file__).resolve().parent
    app = Flask(
        __name__,
        template_folder=str(base_dir / "templates"),
        static_folder=str(base_dir / "static"),
    )
    app.register_blueprint(build_blueprint(camera, classifier, state))
    return app
