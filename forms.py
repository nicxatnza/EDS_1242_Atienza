from flask_wtf import FlaskForm
from wtforms import StringField, PasswordField, SubmitField, SelectField
from wtforms.validators import InputRequired, Email, Length, EqualTo


class RegisterForm(FlaskForm):
    full_name = StringField(
        "Full Name",
        validators=[InputRequired(message="Full name is required."), Length(min=2, max=120)]
    )
    email = StringField(
        "Email Address",
        validators=[InputRequired(message="Email is required."), Email(message="Enter a valid email address."), Length(max=150)]
    )
    password = PasswordField(
        "Password",
        validators=[InputRequired(message="Password is required."), Length(min=6, message="Use at least 6 characters.")]
    )
    confirm_password = PasswordField(
        "Confirm Password",
        validators=[
            InputRequired(message="Please confirm your password."),
            EqualTo("password", message="Passwords must match.")
        ]
    )
    submit = SubmitField("Create Research Account")


class LoginForm(FlaskForm):
    email = StringField(
        "Email Address",
        validators=[InputRequired(message="Email is required."), Email(message="Enter a valid email address.")]
    )
    password = PasswordField(
        "Password",
        validators=[InputRequired(message="Password is required.")]
    )
    submit = SubmitField("Sign In to Dashboard")


class LogoutForm(FlaskForm):
    submit = SubmitField("Sign Out")


class RunPipelineForm(FlaskForm):
    period_window = SelectField(
        "5-Year Observation Window Filter",
        choices=[
            ("2014-2018", "2014–2018 (Approved Primary Subset — ICRISAT Patancheru)"),
            ("2009-2013", "2009–2013 (Secondary Historical Comparison Window)")
        ],
        default="2014-2018"
    )
    submit = SubmitField("Run / Refresh Analysis Pipeline")