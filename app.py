from flask import Flask, render_template
import os                              
from auth.login import bp as auth_bp
from employee import bp as employee_bp  
#from employee_image import bp as employee_image_bp  

app = Flask(__name__)
app.secret_key = os.urandom(24)         # 👈 Secret key for session handling

# Register blueprints
app.register_blueprint(auth_bp)         # Login routes
app.register_blueprint(employee_bp)     # Employee detail routes
#app.register_blueprint(employee_image_bp) 


@app.route("/")
def employee_page():
    return render_template("login.html") 


if __name__ == "__main__":
    app.run(debug=True)
