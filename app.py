from flask import Flask, render_template, request,redirect,url_for,session
import csv
import pandas as pd
import pickle 
import os
from datetime import datetime
from pathlib import Path
import sqlite3
from flask_wtf.csrf import CSRFProtect
from werkzeug.security import check_password_hash, generate_password_hash

database_path_value = os.environ.get("DATABASE_PATH")
if database_path_value:
    DATABASE_PATH = Path(database_path_value)
    if not DATABASE_PATH.is_absolute():
        DATABASE_PATH = (
            Path(__file__).resolve().parent / DATABASE_PATH
        ).resolve()
else:
    DATABASE_PATH = Path(__file__).resolve().with_name("emergency.db")
HOSPITAL_SEED_PATH = Path(__file__).resolve().with_name("hospital_seed.csv")
ALLOWED_CITIES = {
    'Aliganj', 'Gomti Nagar', 'Hazratganj', 'Indira Nagar',
    'Charbagh', 'Chowk', 'Aminabad', 'Mahanagar', 'Kanpur Road',
    'Faizabad Road', 'Raebareli Road', 'Sitapur Road', 'Alambagh',
    'Dubagga', 'Ashiyana', 'Chinhat'
}
DEMO_HOSPITAL_CONTACT = 'DEMO ONLY - NO REAL CONTACT'


def get_connection():
    DATABASE_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(DATABASE_PATH))
    try:
        conn.execute('PRAGMA foreign_keys = ON')
        if conn.execute('PRAGMA foreign_keys').fetchone()[0] != 1:
            raise RuntimeError('Could not enable SQLite foreign-key enforcement.')
    except Exception:
        conn.close()
        raise
    return conn


def load_hospital_seed():
    expected_fields = ['name', 'beds', 'ambulances', 'distance', 'area', 'contact']
    hospitals = []
    seen_areas = set()
    seen_names = set()

    with HOSPITAL_SEED_PATH.open(newline='', encoding='utf-8-sig') as seed_file:
        reader = csv.DictReader(seed_file)
        if reader.fieldnames != expected_fields:
            raise ValueError('Hospital seed CSV has an unexpected header.')

        for row_number, row in enumerate(reader, start=2):
            if None in row or any(value is None for value in row.values()):
                raise ValueError(
                    'Hospital seed CSV contains an invalid row at line '
                    + str(row_number)
                    + '.'
                )

            name = row['name'].strip()
            area = row['area'].strip()
            contact = row['contact'].strip()
            if not name.startswith('DEMO ONLY - Fictional Facility '):
                raise ValueError('Hospital seed names must identify fictional demo data.')
            if contact != DEMO_HOSPITAL_CONTACT:
                raise ValueError('Hospital seed contacts must be demo placeholders.')
            if area not in ALLOWED_CITIES:
                raise ValueError('Hospital seed contains an unsupported city area.')
            if area in seen_areas:
                raise ValueError('Hospital seed contains a duplicate city area.')
            if name in seen_names:
                raise ValueError('Hospital seed contains a duplicate facility name.')

            numeric_values = []
            for field in ('beds', 'ambulances', 'distance'):
                value = row[field].strip()
                if not value.isascii() or not value.isdecimal():
                    raise ValueError(
                        'Hospital seed contains an invalid numeric value at line '
                        + str(row_number)
                        + '.'
                    )
                numeric_values.append(int(value))

            beds, ambulances, distance = numeric_values
            if beds <= 0 or ambulances <= 0 or not 1 <= distance <= 19:
                raise ValueError('Hospital seed contains values outside allowed ranges.')

            hospitals.append((name, beds, ambulances, distance, area, contact))
            seen_areas.add(area)
            seen_names.add(name)

    if not hospitals or seen_areas != ALLOWED_CITIES:
        raise ValueError('Hospital seed must include one fictional facility per allowed area.')

    return hospitals

def create_db():
    conn = get_connection()
    cursor = None
    try:
        conn.execute('BEGIN IMMEDIATE')
        cursor = conn.cursor()
        cursor.execute(
            'create table if not exists users('
            'id integer primary key autoincrement,'
            'username varchar not null unique,password varchar not null)'
        )
        cursor.execute(
            'create table if not exists hospitals('
            'id integer primary key autoincrement,name varchar not null,'
            'beds int,ambulances int,distance int,area varchar,contact text)'
        )
        cursor.execute(
            'create table if not exists emergencies('
            'id integer primary key autoincrement,user_id int,'
            'patient_name varchar not null,age int check (age>0),gender varchar,'
            'blood_group varchar,contact varchar,city varchar,landmark varchar,'
            'emergency_type varchar,consciousness varchar,breathing text,'
            'bleeding varchar,urgency_score int,hospital_id int,predicted_time float,'
            'priority varchar,priority_color varchar,priority_msg varchar,status varchar,'
            'timestamp datetime default current_timestamp,'
            'foreign key(user_id) references users(id),'
            'foreign key(hospital_id) references hospitals(id))'
        )

        hospital_count = cursor.execute(
            'select count(*) from hospitals'
        ).fetchone()[0]
        if hospital_count == 0:
            hospitals = load_hospital_seed()
            cursor.executemany(
                'insert into hospitals '
                '(name,beds,ambulances,distance,area,contact) '
                'values (?,?,?,?,?,?)',
                hospitals
            )

        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        try:
            if cursor is not None:
                cursor.close()
        finally:
            conn.close()
               
app = Flask(__name__) 

secret_key = os.environ.get("SECRET_KEY")
if not secret_key:
    raise RuntimeError("SECRET_KEY environment variable must be set.")
app.config["SECRET_KEY"] = secret_key
app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=(
        os.environ.get("APP_ENV", "").lower() == "production"
        or os.environ.get("RENDER", "").lower() == "true"
    ),
)
csrf = CSRFProtect(app)

create_db()



with open('model.pkl', 'rb') as f:  # as the model.py ---> model.pkl and now no need to be trained everytime we run the url.
    model = pickle.load(f)


@app.route('/') 
def home():
    if 'user_id' not in session:
        return redirect(url_for('login'))
    
    
    return render_template('index.html')  


@app.route('/login',methods=['GET','POST'])
def login():
    if request.method == 'GET':
        return render_template('login_page.html')
    
    username = request.form.get('username')
    password = request.form.get('password')
    try:
        conn = get_connection()
    except sqlite3.Error:
        app.logger.exception('Database connection failed during login')
        return render_template(
            'login_page.html',
            error='Unable to access the database. Please try again.'
        )
    cursor = None

    try:
        cursor = conn.cursor()
        cursor.execute('SELECT id, password FROM users WHERE username=?', (username,))
        user = cursor.fetchone()
        
        if user:
            try:
                password_matches = check_password_hash(user[1], password)
            except (TypeError, ValueError):
                password_matches = False

            if password_matches:
                session['user_id'] = user[0]
                return redirect(url_for('home'))

        return render_template(
            'login_page.html',
            error='Invalid username or password'
        )
    except sqlite3.Error:
        app.logger.exception('Database query failed during login')
        return render_template(
            'login_page.html',
            error='Unable to access the database. Please try again.'
        )
    finally:
        try:
            if cursor is not None:
                cursor.close()
        finally:
            conn.close()


@app.route('/logout', methods=['POST'])
def logout():
    session.clear()
    return redirect(url_for('login'))


@app.route('/signup', methods=['GET', 'POST'])
def signup():
    if request.method == 'GET':
        return render_template('sign_up.html')
    
    username = request.form.get('username')
    password = request.form.get('password')

    if not username or len(username) < 3:
        return render_template('sign_up.html', error='Username must be 3+ characters')

    if not password or len(password) < 6:
        return render_template('sign_up.html', error='Password must be 6+ characters')

    conn = None
    cursor = None

    try:
        password_hash = generate_password_hash(password)
        conn = get_connection()
        cursor = conn.cursor()
        cursor.execute(
            'INSERT INTO users (username, password) VALUES (?, ?)',
            (username, password_hash)
        )
        user_id = cursor.lastrowid
        conn.commit()
    except sqlite3.IntegrityError as error:
        try:
            conn.rollback()
            cursor.execute('SELECT 1 FROM users WHERE username=?', (username,))
            username_exists = cursor.fetchone() is not None
        except sqlite3.Error:
            app.logger.exception('Could not identify signup integrity error')
            return render_template('sign_up.html', error='Database error. Try again.')

        if username_exists:
            return render_template('sign_up.html', error='Username already exists')
        app.logger.error('Signup failed due to an integrity constraint: %s', error)
        return render_template('sign_up.html', error='Database error. Try again.')
    except sqlite3.Error:
        return render_template('sign_up.html', error='Database error. Try again.')
    except Exception:
        app.logger.exception('Unexpected error during signup')
        return render_template('sign_up.html', error='An unexpected error occurred. Please try again.')
    finally:
        try:
            if cursor is not None:
                cursor.close()
        finally:
            if conn is not None:
                conn.close()

    try:
        session['user_id'] = user_id
    except Exception:
        app.logger.exception('Account created but automatic login failed')
        return render_template(
            'login_page.html',
            error='Your account was created, but automatic sign-in failed. Please log in.'
        )

    return redirect(url_for('home'))


@app.route('/predict', methods=['POST'])   
def predict():

    if 'user_id' not in session:
        return redirect(url_for('login'))
    
    user_id = session['user_id']
    conn = None
    cursor = None

    try:
        patient_name = request.form.get('patient_name', '').strip()
        age_value = request.form.get('age', '').strip()
        contact = request.form.get('contact', '').strip()
        city = request.form.get('city', '').strip()
        landmark = request.form.get('landmark', '').strip() or 'N/A'
        gender_value = request.form.get('gender', '').strip()
        blood_group_value = request.form.get('blood_group', '').strip()
        emergency_type_value = request.form.get('emergency_type', '').strip()
        consciousness = request.form.get('consciousness', '').strip()
        breathing = request.form.get('breathing', '').strip()
        bleeding_value = request.form.get('bleeding', '').strip()

        if not patient_name:
            return render_template('index.html', error='Patient name is required.')
        if not age_value.isascii() or not age_value.isdecimal():
            return render_template(
                'index.html',
                error='Enter a valid whole-number age between 1 and 120.'
            )
        try:
            age = int(age_value)
        except ValueError:
            return render_template(
                'index.html',
                error='Enter a valid whole-number age between 1 and 120.'
            )
        if not 1 <= age <= 120:
            return render_template(
                'index.html',
                error='Enter a valid whole-number age between 1 and 120.'
            )
        if (
            not contact.isascii()
            or not contact.isdigit()
            or len(contact) != 10
            or contact[0] not in '6789'
        ):
            return render_template(
                'index.html',
                error='Enter a valid Indian mobile number - a valid 10 digit.'
            )

        if city not in ALLOWED_CITIES:
            return render_template('index.html', error='Select a valid city area.')

        allowed_genders = {'Male', 'Female', 'Other'}
        if gender_value and gender_value not in allowed_genders:
            return render_template('index.html', error='Select a valid gender.')
        gender = gender_value or 'N/A'

        allowed_blood_groups = {
            'A+', 'A-', 'B+', 'B-', 'O+', 'O-', 'AB+', 'AB-'
        }
        if blood_group_value and blood_group_value not in allowed_blood_groups:
            return render_template('index.html', error='Select a valid blood group.')
        blood_group = blood_group_value or 'Unknown'

        allowed_emergency_types = {
            'Cardiac arrest', 'Road accident', 'Stroke',
            'Respiratory distress', 'Heavy bleeding', 'Burns',
            'Poisoning', 'Fracture / Trauma', 'Unconscious',
            'Animal Bite', 'Hypothermia', 'Heat Stroke', 'Acute Psychosis',
            'Panic Attack', 'Labour Pain', 'Pregnancy Complication',
            'Head Injury', 'Allergic Reactions', 'Other'
        }
        if emergency_type_value and emergency_type_value not in allowed_emergency_types:
            return render_template(
                'index.html',
                error='Select a valid emergency type.'
            )
        emergency_type = emergency_type_value or 'Other'

        allowed_consciousness = {
            'fully_conscious', 'confused', 'semi_conscious', 'unconscious'
        }
        if consciousness not in allowed_consciousness:
            return render_template(
                'index.html',
                error='Select a valid consciousness status.'
            )

        allowed_breathing = {'normal', 'laboured', 'rapid', 'absent'}
        if breathing not in allowed_breathing:
            return render_template(
                'index.html',
                error='Select a valid breathing status.'
            )

        allowed_bleeding = {'none', 'minor', 'moderate', 'severe'}
        if bleeding_value and bleeding_value not in allowed_bleeding:
            return render_template(
                'index.html',
                error='Select a valid bleeding severity.'
            )
        bleeding = bleeding_value or 'none'

        # ──────────────────────────────────────────────────
        #   — Derive URGENCY level  from patient condition
        #  patients symptoms --> severity level  will decide urgency as 1(mild/stable),2(urgent),3(critical). 
        #  We do NOT ask the user for urgency directly.
        #  A panicking caller always says "CRITICAL".
        #  Instead we calculate it from real clinical inputs:
        #  consciousness + breathing + bleeding
        #
        #  T
        # ──────────────────────────────────────────────────
        urgency = 1  # default: mild

        # Consciousness check
        if consciousness == 'unconscious':
            urgency = 3
        elif consciousness in ['confused', 'semi_conscious']:
            urgency = max(urgency, 2)

        # Breathing check
        if breathing == 'absent':
            urgency = 3
        elif breathing in ['laboured', 'rapid']:
            urgency = max(urgency, 2)

        # Bleeding overrides
        if bleeding == 'severe':
            urgency = 3
        elif bleeding == 'moderate':
            urgency = max(urgency, 2)

        # ──────────────────────────────────────────────────
        #   — Derive TRAFFIC level from current time
        #
        #  We do NOT ask the user for traffic.
        #  A panicking caller doesn't notice traffic.
        #  We check the clock instead.
        #
        #  Lucknow rush hours: 8–10am and 5–8pm
        # ──────────────────────────────────────────────────
        hour = datetime.now().hour  #2026-05-29 18:45:12----> only the hour part i.e.  18 as in 6 pm 

        if 8 <= hour <= 10 or 17 <= hour <= 20:
            traffic = 3   # rush hour — heavy
        elif 11 <= hour <= 16:
            traffic = 2   # afternoon — moderate
        else:
            traffic = 1   # night/early morning — clear

    



        conn=get_connection()
        conn.execute('BEGIN IMMEDIATE')
        cursor=conn.cursor()
        cursor.execute('select * from hospitals where area = ? and beds>0 and ambulances> 0 order by distance limit 1',(city,))
        best=cursor.fetchone()
            
        if best is None :
            conn.rollback()
            return render_template(
                'result.html',
                error='NO ELIGIBLE HOSPITAL AVAILABLE IN YOUR SELECTED AREA. PLEASE CALL 108.'
            )

        
        hospital_id=best[0]
        distance  = (best[4])
    


        input_data = pd.DataFrame({
                'Distance': [distance],
                'Traffic':  [traffic],
                'Urgency':  [urgency]
            })

        predicted_time = round(float(model.predict(input_data)[0]), 1)


        if predicted_time <= 10:
                priority       = "P3 — Stable"
                priority_color = "green"
                priority_msg   = "Ambulance dispatched. Proceed to hospital."
        elif predicted_time <= 20:
                priority       = "P2 — Urgent"
                priority_color = "orange"
                priority_msg   = "Moving fast. Hospital has been alerted."
        else:
                priority       = "P1 — Critical"
                priority_color = "red"
                priority_msg   = "CRITICAL — ICU being prepared. Do not wait."




        cursor.execute('''
        INSERT INTO emergencies (
        user_id,patient_name, age, gender, blood_group, contact, 
            city, landmark, emergency_type, consciousness, breathing, 
            bleeding, urgency_score, hospital_id, predicted_time,priority,priority_color,priority_msg, status
        ) 
        VALUES (?,?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ? , ? , ?)
    ''', (
        user_id, patient_name, age, gender, blood_group, contact, city, landmark,
        emergency_type, consciousness, breathing, bleeding, urgency, 
        hospital_id, 
        predicted_time, priority,priority_color,priority_msg,'pending'
    ))  
            
    

    

        conn.commit()
        return redirect(url_for('success'))
    
    except sqlite3.Error as e:
        if conn is not None:
            try:
                conn.rollback()
            except sqlite3.Error:
                app.logger.exception('Failed to roll back emergency submission')
        return render_template('index.html', error='Database error. Please try again.')
    except Exception as e:
        if conn is not None:
            try:
                conn.rollback()
            except sqlite3.Error:
                app.logger.exception('Failed to roll back emergency submission')
        return render_template('index.html', error='An error occurred. Please try again.')
    finally:
        try:
            if cursor is not None:
                cursor.close()
        finally:
            if conn is not None:
                conn.close()



@app.route('/success')
def success():

    if 'user_id' not in session:
        return redirect(url_for('login'))
    # Get the LAST emergency from database
    conn = get_connection()
    cursor = None
    try:
        cursor = conn.cursor()
        cursor.execute(
            'SELECT * FROM emergencies WHERE user_id = ? ORDER BY id DESC LIMIT 1',
            (session['user_id'],)
        )
        emergency = cursor.fetchone()
        if not emergency:
            return redirect(url_for('home'))

        hospital_id = emergency[14]
        cursor.execute('SELECT * FROM hospitals WHERE id = ?', (hospital_id,))
        hospital = cursor.fetchone()
    finally:
        try:
            if cursor is not None:
                cursor.close()
        finally:
            conn.close()
    
    # Extract data
    patient_name = emergency[2]
    age = emergency[3]
    gender = emergency[4]
    blood_group = emergency[5]
    contact = emergency[6]
    landmark = emergency[8]
    emergency_type = emergency[9]
    consciousness = emergency[10]
    breathing = emergency[11]
    bleeding = emergency[12]
    urgency = emergency[13]
    predicted_time = emergency[15]
    priority = emergency[16]
    priority_color = emergency[17]
    priority_msg = emergency[18]
    
   
    hospital_name = hospital[1]
    hospital_area = hospital[5]
    distance = hospital[4]
    beds = hospital[2]
    ambulances = hospital[3]
    hosp_contact = hospital[6]
    
 
    
    return render_template('result.html',
                           patient_name=patient_name,
                           age=age,
                           gender=gender,
                           blood_group=blood_group,
                           contact=contact,
                           landmark=landmark,
                           emergency_type=emergency_type,
                           consciousness=consciousness,
                           breathing=breathing,
                           bleeding=bleeding,
                           urgency=urgency,
                           hospital_name=hospital_name,
                           area=hospital_area,
                           distance=distance,
                           beds=beds,
                           ambulance=ambulances,
                           hosp_contact=hosp_contact,
                           predicted_time=predicted_time,
                           priority=priority,
                           priority_color=priority_color,
                           priority_msg=priority_msg)
   

if __name__ == '__main__':
    app.run(debug=False)
