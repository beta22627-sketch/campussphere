import os
from flask import Flask, jsonify, render_template
from sqlalchemy import event
from sqlalchemy.engine import Engine

from config import Config
from extensions import csrf, db, login_manager
from models import User


@event.listens_for(Engine, "connect")
def _set_sqlite_pragma(dbapi_connection, connection_record):
    """Enable foreign key enforcement and WAL mode for SQLite connections."""
    cursor = dbapi_connection.cursor()
    cursor.execute("PRAGMA foreign_keys=ON")
    try:
        cursor.execute("PRAGMA journal_mode=WAL")
    except Exception:
        pass
    cursor.close()


def create_app(config_class=Config) -> Flask:
    if os.environ.get("VERCEL"):
        app = Flask(__name__, instance_path="/tmp/campussphere_instance")
    else:
        app = Flask(__name__, instance_relative_config=True)
    app.config.from_object(config_class)

    os.makedirs(app.instance_path, exist_ok=True)

    db.init_app(app)
    login_manager.init_app(app)
    csrf.init_app(app)

    @login_manager.user_loader
    def load_user(user_id):
        return db.session.get(User, int(user_id))

    @app.route("/healthz")
    def healthz():
        return jsonify({"status": "ok"}), 200

    # Register blueprints when present
    from blueprints.auth import auth_bp
    from blueprints.main import main_bp
    from blueprints.bite import bite_bp
    from blueprints.hub import hub_bp
    from blueprints.one import one_bp
    from blueprints.intern import intern_bp

    app.register_blueprint(auth_bp)
    app.register_blueprint(main_bp)
    app.register_blueprint(bite_bp, url_prefix="/bite")
    app.register_blueprint(hub_bp, url_prefix="/hub")
    app.register_blueprint(one_bp, url_prefix="/one")
    app.register_blueprint(intern_bp, url_prefix="/intern")

    @app.errorhandler(403)
    def forbidden(error):
        return render_template("errors/403.html"), 403

    @app.errorhandler(404)
    def not_found(error):
        return render_template("errors/404.html"), 404

    @app.errorhandler(500)
    def server_error(error):
        db.session.rollback()
        return render_template("errors/500.html"), 500

    with app.app_context():
        db.create_all()
        if not app.config.get("TESTING", False):
            from seed import seed_database

            seed_database()

    return app


app = create_app()

if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000, debug=False)
