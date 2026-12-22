import os, logging

from dotenv import load_dotenv
from pathlib import Path
from flask import Flask, jsonify, request
from flask_cors import CORS
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address
from flask_login import LoginManager, current_user, login_required, login_user, logout_user
from flask_bcrypt import Bcrypt
import src.exceptions as exceptions

try:
    from models import db, User
except ImportError:
    from models import db, User

import src.getTransactions as getTransactions
import src.uploadTransaction as uploadTransaction
import src.pullReport as pullReport
import src.getUserData as getUserData

load_dotenv(os.path.join(os.path.dirname(__file__), '.env'))

app = Flask(__name__)

from werkzeug.middleware.proxy_fix import ProxyFix
app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)

app.config["SECRET_KEY"] = os.getenv("SECRET_KEY", "dev-secret-key")
if os.getenv("ENVIRONMENT_TYPE") != "DEV" and app.config["SECRET_KEY"] == "dev-secret-key":
    raise RuntimeError("SECRET_KEY must be set outside DEV")

if os.getenv('ENVIRONMENT_TYPE') == 'DEV':
    app.config["SESSION_COOKIE_SECURE"] = False   
    app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
else:
    app.config["SESSION_COOKIE_SECURE"] = True   
    app.config["SESSION_COOKIE_SAMESITE"] = "None"
    app.config["SESSION_COOKIE_DOMAIN"] = "financeable.cc"
    app.config["SESSION_COOKIE_HTTPONLY"] = True

database_location = os.environ.get("DATABASE_LOCATION")

if database_location:
    app.config["SQLALCHEMY_DATABASE_URI"] = f"sqlite:///{Path(database_location).resolve().as_posix()}"

else:
    raise exceptions.BadDatabasePath

app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False
db.init_app(app)

with app.app_context():
    db.create_all()

CORS(app, origins=["https://financeable.cc", "http://localhost:5173", "https://jirrer.github.io"], supports_credentials=True)

login_manager = LoginManager()
login_manager.init_app(app)

bcrypt = Bcrypt(app)

@login_manager.user_loader
def load_user(id):
    try:
        user = db.session.get(User, int(id)) if id else None
        return user
    except Exception:
        return None

def _user_payload(user: User):
    return {
        "id": user.id,
        "username": user.username,
        "email": user.email,
    }

def get_user_key():
    currentUser:User = current_user

    if currentUser.is_authenticated:
        return f"user:{currentUser.id}"
    
    return f"ip:{get_remote_address()}"

# Configure storage backend for Flask-Limiter via env var `RATELIMIT_STORAGE_URI`.
# Examples: redis://localhost:6379 or memory://
storage_uri = os.getenv("RATELIMIT_STORAGE_URI", "memory://")

if storage_uri.startswith("memory"):
    logging.getLogger(__name__).warning(
        "RATELIMIT_STORAGE_URI not set; using in-memory storage. Not recommended for production."
    )

limiter = Limiter(
    key_func=get_user_key,
    app=app,
    default_limits=["30 per minute"],
    storage_uri=storage_uri,
)

@app.route("/valid-user")
@login_required
@limiter.limit("60 per minute; 2000 per day")
def validUser():
    return jsonify({"status": "success", "user": _user_payload(current_user)}), 200

@app.route("/register", methods=["POST"])
@limiter.limit("1 per day")
def register():
    data = request.json
    
    username = data.get("username", "").strip()
    password = data.get("password", "")
    email = data.get("email")

    if not username or not password:
        return jsonify({"error": "Missing username or password"}), 400

    existing_user = User.query.filter_by(username=username).first()
    if existing_user:
        return jsonify({"error": "Username already exists"}), 409

    user = User(
        username=username,
        password=bcrypt.generate_password_hash(password).decode("utf-8"),
        email=email,
    )
    db.session.add(user)
    db.session.commit()
    login_user(user)

    return jsonify({"status": "success", "user": _user_payload(user)}), 201

@app.route("/login", methods=["POST"])
@limiter.limit("60 per minute; 2000 per day")
def login():
    data = request.json

    username = data.get("username", "").strip()
    password = data.get("password", "")

    if not username or not password:
        return jsonify({"error": "Missing username or password"}), 400

    user = User.query.filter_by(username=username).first()

    try:
        password_matches = user and bcrypt.check_password_hash(user.password, password)
    except ValueError:
        password_matches = False

    if not password_matches:
        return jsonify({"error": "Invalid credentials"}), 401

    login_user(user)
    return jsonify({"status": "success", "user": _user_payload(user)}), 200

@app.route("/logout", methods=["POST"])
@limiter.limit("60 per minute; 20000 per day")
def logout():
    if current_user.is_authenticated:
        logout_user()

    return jsonify({"status": "success"}), 200

@app.route("/create-report", methods=['POST'])
@login_required
@limiter.limit("10 per minute; 200 per day")
def get_transations():
    try:
        submittedFiles = request.files.getlist('report')

        if not submittedFiles:
            return 'No file(s) submitted', 400

        return_type = request.form.get('returnType', '').upper()

        match (return_type.upper()):
            case getTransactions.ReturnType.JSON.name:
                listOfAllTransactions:list = [getTransactions.run(file, getTransactions.ReturnType.JSON) for file in submittedFiles]

            case _: raise exceptions.BadReturnType

        output = []

        for transactions in listOfAllTransactions:
            match (return_type):
                case getTransactions.ReturnType.JSON.name:
                    if not all(isinstance(v, dict) for v in transactions.values()):
                        raise NotImplemented
                    
                    for transaction in list(transactions.values()):
                        output.append(transaction) 

                case '': raise exceptions.NullReturnType

                case _: raise exceptions.BadReturnType

        return jsonify({"Status": "Success", "transactions": output}), 200

    # except exceptions.MissingHeader:
    #     return jsonify({"Status": "fail", "message": "CSV file is missing valid headers"}), 400
    
    except exceptions.BadDateInput:
        return jsonify({"Status": "fail", "message": "CSV file has a bad date input"}), 400
    
    except exceptions.NullReturnType:
        return jsonify({'Status': 'Fail', 'Message': "Null Return Type"}), 404
    
    except exceptions.BadReturnType:
        return jsonify({'Status': 'Fail', 'Message': "Invalid Return Type"}), 403

@app.route("/upload-report", methods=['POST'])
@login_required
@limiter.limit("10 per minute; 200 per day")
def upload_report():
    data = request.json

    user = _user_payload(current_user)

    if 'transactions' not in data: return 'null transactions', 400

    try:
        for t in data['transactions'].values():
            t.pop('combined_index', None)
            
        uploadTransaction.run(int(user['id']), data['transactions'])

        return jsonify({"Status": "Success"}), 200

    except Exception as e:
        import traceback
        traceback.print_exc()
        return str(e), 500
    
@app.route("/get-report", methods=["POST"])
@login_required
@limiter.limit("60 per minute; 2000 per day")
def get_report():
    data = request.json

    user = _user_payload(current_user)

    print(user)

    try:
        if 'date_start' not in data:
            raise exceptions.NullDateInput
        
        if 'date_end' not in data:
            raise exceptions.NullDateInput

        report = pullReport.run(
            userID=user['id'], 
            dateStartInput=data['date_start'], 
            dateEndInput=data['date_end'], 
            returnType=data['return_type']
        )

        return jsonify({'status': 'success', 'report': report}), 200
    
    except exceptions.NullDateInput:
        return jsonify({'Status': 'Fail', 'Message': "Null Start or end Date"}), 400
    
    except exceptions.BadDateInput:
        return jsonify({'Status': 'Fail', 'Message': "Invalid Date Format"}), 400

@app.route("/get-user-data") # To-Do: needs refactoring
@login_required
@limiter.limit("60 per minute; 2000 per day")
def get_user_data():
    user = _user_payload(current_user)

    try:
        report = getUserData.run(userID=user['id'])

        return jsonify({'status': 'success', 'report': report}), 200
    except Exception as e:
        print(e)
        return str(e), 500

if __name__ == "__main__":
    host = os.getenv("FLASK_RUN_HOST", "127.0.0.1")
    port = int(os.getenv("FLASK_RUN_PORT", "5001"))
    app.run(debug=True, host=host, port=port)