import json
import os
from flask import Flask, render_template, redirect, url_for, flash, send_from_directory, abort
from flask_login import LoginManager, login_user, login_required, logout_user, current_user
from werkzeug.security import generate_password_hash, check_password_hash

from models import db, User
from forms import RegisterForm, LoginForm, LogoutForm, RunPipelineForm
from analysis.pipeline import run_full_pipeline, PipelineValidationError

BASE_DIR = os.path.abspath(os.path.dirname(__file__))

app = Flask(__name__, instance_relative_config=True)
app.config["SECRET_KEY"] = os.environ.get("FLASK_SECRET_KEY", "dev-agr01-atienza-1242-change-in-prod")
app.config["SQLALCHEMY_DATABASE_URI"] = "sqlite:///" + os.path.join(app.instance_path, "research_app.db")
app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False

db.init_app(app)
login_manager = LoginManager(app)
login_manager.login_view = "login"
login_manager.login_message = "Please sign in to access the protected AGR-01 research dashboard."


@login_manager.user_loader
def load_user(user_id):
    return db.session.get(User, int(user_id))


@app.context_processor
def inject_global_forms():
    return {"logout_form": LogoutForm()}


def load_or_generate_results(period_window: str = "2014-2018", force_refresh: bool = False) -> dict:
    summary_path = os.path.join(BASE_DIR, "outputs", "tables", "summary_results.json")
    if not force_refresh and os.path.exists(summary_path):
        with open(summary_path, "r", encoding="utf-8") as f:
            cached = json.load(f)
        if cached.get("filter", {}).get("period_window") == period_window:
            return cached

    return run_full_pipeline(
        raw_csv_path=os.path.join(BASE_DIR, "data", "ICRISAT Weather 1978 to 2018.csv"),
        cleaned_csv_path=os.path.join(BASE_DIR, "data", "cleaned_agr01_icrisat.csv"),
        static_dir=os.path.join(BASE_DIR, "outputs", "static"),
        anim_dir=os.path.join(BASE_DIR, "outputs", "animations"),
        tables_dir=os.path.join(BASE_DIR, "outputs", "tables"),
        period_window=period_window,
    )


@app.route("/")
def home():
    return render_template("home.html")


@app.route("/about")
def about():
    return render_template("about.html")


@app.route("/register", methods=["GET", "POST"])
def register():
    if current_user.is_authenticated:
        return redirect(url_for("dashboard"))

    form = RegisterForm()
    if form.validate_on_submit():
        normalized_email = form.email.data.strip().lower()
        existing = User.query.filter_by(email=normalized_email).first()
        if existing:
            flash("An account with that email already exists. Please sign in instead.", "error")
            return render_template("register.html", form=form)

        new_user = User(
            full_name=form.full_name.data.strip(),
            email=normalized_email,
            password_hash=generate_password_hash(form.password.data),
        )
        db.session.add(new_user)
        db.session.commit()
        flash("Account created successfully! Please sign in to open the AGR-01 dashboard.", "success")
        return redirect(url_for("login"))

    return render_template("register.html", form=form)


@app.route("/login", methods=["GET", "POST"])
def login():
    if current_user.is_authenticated:
        return redirect(url_for("dashboard"))

    form = LoginForm()
    if form.validate_on_submit():
        normalized_email = form.email.data.strip().lower()
        user = User.query.filter_by(email=normalized_email).first()
        if user and check_password_hash(user.password_hash, form.password.data):
            login_user(user)
            flash(f"Welcome back, {user.full_name}! Authenticated session started.", "success")
            return redirect(url_for("dashboard"))
        flash("Invalid email address or password. Please check your credentials.", "error")

    return render_template("login.html", form=form)


@app.route("/logout", methods=["POST"])
@login_required
def logout():
    logout_user()
    return render_template("logout.html")


@app.route("/dashboard")
@login_required
def dashboard():
    pipeline_form = RunPipelineForm()
    try:
        results = load_or_generate_results(period_window="2014-2018", force_refresh=False)
        pipeline_form.period_window.data = results["filter"]["period_window"]
    except PipelineValidationError as exc:
        flash(f"Data Pipeline Error: {exc}", "error")
        results = None
    return render_template("dashboard.html", results=results, pipeline_form=pipeline_form)


@app.route("/run-analysis", methods=["POST"])
@login_required
def run_analysis():
    pipeline_form = RunPipelineForm()
    selected_window = pipeline_form.period_window.data or "2014-2018"
    try:
        results = load_or_generate_results(period_window=selected_window, force_refresh=True)
        flash(
            f"Pipeline completed in {results['processing_time_ms']} ms for {selected_window} "
            f"({results['cleaning']['final_row_count']} daily records analyzed).",
            "success",
        )
    except PipelineValidationError as exc:
        flash(f"Pipeline Validation Error: {exc}", "error")
    return redirect(url_for("dashboard"))


@app.route("/dataset")
@login_required
def dataset_view():
    try:
        results = load_or_generate_results(period_window="2014-2018", force_refresh=False)
    except PipelineValidationError as exc:
        flash(f"Data Pipeline Error: {exc}", "error")
        results = None
    return render_template("dataset.html", results=results)


@app.route("/outputs/static/<path:filename>")
@login_required
def protected_static_output(filename):
    directory = os.path.join(BASE_DIR, "outputs", "static")
    if not os.path.exists(os.path.join(directory, filename)):
        abort(404)
    return send_from_directory(directory, filename)


@app.route("/outputs/animations/<path:filename>")
@login_required
def protected_animation_output(filename):
    directory = os.path.join(BASE_DIR, "outputs", "animations")
    if not os.path.exists(os.path.join(directory, filename)):
        abort(404)
    return send_from_directory(directory, filename)


@app.route("/outputs/tables/<path:filename>")
@login_required
def protected_table_output(filename):
    directory = os.path.join(BASE_DIR, "outputs", "tables")
    if not os.path.exists(os.path.join(directory, filename)):
        abort(404)
    return send_from_directory(directory, filename, as_attachment=True)


@app.errorhandler(404)
def not_found_error(error):
    return render_template("error.html", code=404, message="The requested research page or asset was not found."), 404


@app.errorhandler(405)
def method_not_allowed_error(error):
    return render_template("error.html", code=405, message="Invalid request method. Use the provided page buttons."), 405


if __name__ == "__main__":
    os.makedirs(app.instance_path, exist_ok=True)
    with app.app_context():
        db.create_all()
    app.run(debug=True)