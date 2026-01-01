import cv2
import os
import numpy as np
import sqlite3
import pickle
import serial
import serial.tools.list_ports
import time
from datetime import datetime
import shutil # Import shutil for directory deletion

class RFIDReader:
    """
    Handles communication with an Arduino-based RFID reader.
    Automatically finds the Arduino port and reads RFID tag data.
    """
    def __init__(self, baudrate=9600):
        self.baudrate = baudrate
        self.serial_connection = None
        self.latest_card_type = None
        self.latest_uid_hex = None
        self.latest_uid_dec = None
        self.latest_uid_size = None
        self.latest_timestamp = None

    def scan_ports(self):
        """Scans for available serial ports and returns a list of port objects."""
        print("Scanning for available ports...")
        ports = serial.tools.list_ports.comports()
        if not ports:
            print("No serial ports found!")
            return []
        print("Available ports:")
        for i, port in enumerate(ports):
            print(f"{i+1}. {port.device} - {port.description}")
        return ports

    def test_arduino_connection(self, port_device):
        """
        Tests if a given serial port is an Arduino running the RFID sketch.
        Sends 'STATUS' and expects 'READY' or 'RFID' in response.
        """
        try:
            test_serial = serial.Serial(port_device, self.baudrate, timeout=3)
            time.sleep(2) # Allow Arduino to reset
            if test_serial.in_waiting > 0:
                test_serial.read_all() # Clear any old data
            test_serial.write(b'STATUS\n')
            start_time = time.time()
            while time.time() - start_time < 3:
                if test_serial.in_waiting > 0:
                    try:
                        line = test_serial.readline().decode('utf-8', errors='ignore').strip()
                        if "READY" in line or "RFID" in line:
                            test_serial.close()
                            return True
                    except UnicodeDecodeError:
                        pass # Ignore lines that can't be decoded
                time.sleep(0.1)
            test_serial.close()
            return False
        except serial.SerialException as e:
            # print(f"Serial exception on {port_device}: {e}") # For debugging
            return False
        except Exception as e:
            print(f"Error testing connection on {port_device}: {e}")
            return False

    def connect(self):
        """
        Connects to an Arduino with RFID code.
        Attempts automatic detection, then falls back to manual selection.
        """
        if self.serial_connection and self.serial_connection.is_open:
            print("Already connected to RFID reader.")
            return True

        print("Searching for Arduino...")
        ports = self.scan_ports()
        
        # Try to identify Arduino by description
        arduino_keywords = ['arduino', 'ch340', 'cp210', 'ftdi', 'usb serial']
        found_port = None
        for port in ports:
            description = port.description.lower()
            if any(keyword in description for keyword in arduino_keywords):
                print(f"Potential Arduino found: {port.device} - {port.description}")
                if self.test_arduino_connection(port.device):
                    found_port = port.device
                    break
        
        if found_port is None:
            print("No Arduino identified by description. Testing all ports for RFID sketch...")
            for port in ports:
                print(f"Testing {port.device}...")
                if self.test_arduino_connection(port.device):
                    found_port = port.device
                    break

        if found_port is None:
            print("Could not find Arduino automatically.")
            return self._manual_port_selection(ports)

        try:
            self.serial_connection = serial.Serial(found_port, self.baudrate, timeout=2)
            time.sleep(2) # Allow Arduino to reset and stabilize
            print(f"✓ Connected to Arduino on {found_port}")
            return True
        except serial.SerialException as e:
            print(f"Failed to connect to {found_port}: {e}")
            return self._manual_port_selection(ports)
        except Exception as e:
            print(f"An unexpected error occurred during connection: {e}")
            return False

    def _manual_port_selection(self, ports):
        """Allows user to manually select port from a list."""
        if not ports:
            return False
        
        while True:
            try:
                choice = input(f"Select port (1-{len(ports)}) or 'q' to quit: ").strip()
                if choice.lower() == 'q':
                    print("Manual port selection cancelled.")
                    return False
                
                port_index = int(choice) - 1
                if 0 <= port_index < len(ports):
                    selected_port = ports[port_index].device
                    try:
                        self.serial_connection = serial.Serial(selected_port, self.baudrate, timeout=2)
                        time.sleep(2)
                        print(f"✓ Connected to {selected_port}")
                        return True
                    except serial.SerialException as e:
                        print(f"Failed to connect to {selected_port}: {e}. Please try another port.")
                    except Exception as e:
                        print(f"An unexpected error occurred connecting to {selected_port}: {e}")
                else:
                    print("Invalid selection. Please enter a valid number.")
            except ValueError:
                print("Please enter a valid number.")

    def disconnect(self):
        """Disconnects from the Arduino."""
        if self.serial_connection and self.serial_connection.is_open:
            self.serial_connection.close()
            print("Disconnected from Arduino.")
        self.serial_connection = None

    def scan_card_data(self, timeout_duration=0.1): # Default to a small timeout for polling
        """
        Sends a SCAN command to Arduino and reads RFID card data.
        Returns a dictionary containing 'uid_hex' if a plausible UID is found,
        or None if no card detected/timeout.
        This version is simpler, directly looking for hex or decimal UIDs in raw lines.
        """
        if not self.serial_connection or not self.serial_connection.is_open:
            return None

        # Clear any previous data for this scan attempt
        # This is important to ensure we only process fresh data for the current scan command
        if self.serial_connection.in_waiting > 0:
            self.serial_connection.read_all()
        
        try: # Outer try-except for serial communication errors
            self.serial_connection.write(b'SCAN\n') # Request scan from Arduino

            start_time = time.time()
            
            while time.time() - start_time < timeout_duration: # Loop for the duration passed by caller (e.g., 0.1s)
                if self.serial_connection.in_waiting > 0:
                    try: # Inner try-except for decoding/parsing errors on individual lines
                        line = self.serial_connection.readline().decode('utf-8', errors='ignore').strip()
                        # Removed debug print for every RFID raw line received.
                        # print(f"DEBUG: RFID raw line received: '{line}'") 

                        if not line:
                            continue
                        
                        # Try to interpret the line if it starts with "UID_HEX:"
                        if line.startswith("UID_HEX:"):
                            raw_hex_uid = line[len("UID_HEX:"):].strip().replace(" ", "")
                            if all(c in '0123456789abcdefABCDEF' for c in raw_hex_uid.lower()):
                                self.latest_uid_hex = raw_hex_uid.upper()
                                self.latest_timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                                return {'uid_hex': self.latest_uid_hex, 'uid_dec': None, 'card_type': None, 'timestamp': self.latest_timestamp}
                        
                        # Try to interpret the line if it starts with "UID_DEC:"
                        elif line.startswith("UID_DEC:"):
                            raw_dec_uid = line[len("UID_DEC:"):].strip()
                            if raw_dec_uid.isdigit():
                                self.latest_uid_dec = raw_dec_uid
                                self.latest_timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                                return {'uid_hex': None, 'uid_dec': self.latest_uid_dec, 'card_type': None, 'timestamp': self.latest_timestamp}

                        # Fallback: Try to interpret the raw line directly as a Hexadecimal UID
                        # Common RFID UIDs are 4 or 7 bytes (8 or 14 hex characters)
                        # Let's consider 6 to 20 characters as a plausible hex UID length
                        elif len(line) >= 6 and len(line) <= 20 and all(c in '0123456789abcdefABCDEF' for c in line.lower()):
                            self.latest_uid_hex = line.upper()
                            self.latest_timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                            return {'uid_hex': None, 'uid_dec': None, 'card_type': None, 'timestamp': self.latest_timestamp}
                        
                        # Fallback: Try to interpret the raw line directly as a Decimal UID
                        # Decimal UIDs are typically longer numbers
                        elif line.isdigit() and len(line) >= 5 and len(line) <= 15: # Arbitrary plausible length for dec UIDs
                            self.latest_uid_dec = line
                            self.latest_timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                            return {'uid_hex': None, 'uid_dec': self.latest_uid_dec, 'card_type': None, 'timestamp': self.latest_timestamp}
                        
                    except Exception as e:
                        # print(f"DEBUG: Error parsing RFID line: {e}") # Uncomment for deeper debugging if needed
                        pass # Ignore errors for lines that don't fit UID patterns
                time.sleep(0.01) # Small delay to prevent busy-waiting if no data

            return None # No plausible UID found within the timeout_duration
            
        except serial.SerialException as e:
            print(f"Serial communication error: {e}")
            self.disconnect()
            return None
        except Exception as e:
            print(f"An unexpected error occurred during RFID scan: {e}")
            return None

class AttendanceSystem:
    """
    Main class for the Face Registration and Attendance System.
    Manages user registration, face capture, model training, and RFID integration.
    """
    def __init__(self, database_name="attendance_system.db", dataset_dir="faces", model_file="face_model.yml", labels_file="face_labels.pkl"):
        self.database_path = database_name
        self.dataset_path = dataset_dir
        self.model_path = model_file
        self.labels_path = labels_file

        self.face_cascade = cv2.CascadeClassifier(cv2.data.haarcascades + 'haarcascade_frontalface_default.xml') # Corrected typo here
        
        self.recognizer = None
        try:
            self.recognizer = cv2.face.LBPHFaceRecognizer_create()
            print("LBPH Face Recognizer initialized.")
        except AttributeError:
            print("Warning: OpenCV 'cv2.face.LBPHFaceRecognizer_create()' not found. Face recognition will not be available.")

        self.rfid_reader = RFIDReader()
        
        if not os.path.exists(self.dataset_path):
            os.makedirs(self.dataset_path)
            
        self._init_database()
        self.label_map = {}
        self.name_map = {}
        self.next_label = 0
        self._load_labels_and_names()
        self._load_model()

    def _init_database(self):
        """Initializes SQLite database tables for users and attendance."""
        conn = None
        try:
            print(f"Attempting to connect to database: {self.database_path}")
            conn = sqlite3.connect(self.database_path)
            cursor = conn.cursor()
            print("Database connected. Checking/creating tables...")
            
            # Create users table
            cursor.execute('''
                CREATE TABLE IF NOT EXISTS users (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    student_id TEXT UNIQUE NOT NULL,
                    name TEXT NOT NULL,
                    rfid_uid_hex TEXT UNIQUE,
                    face_label INTEGER UNIQUE,
                    registration_date TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            ''')
            print("Table 'users' checked/created.")
            
            # Check and add rfid_uid_hex column if it doesn't exist
            cursor.execute("PRAGMA table_info(users)")
            columns = [col[1] for col in cursor.fetchall()]
            if 'rfid_uid_hex' not in columns:
                cursor.execute("ALTER TABLE users ADD COLUMN rfid_uid_hex TEXT UNIQUE")
                print("Added 'rfid_uid_hex' column to 'users' table.")
            if 'face_label' not in columns:
                cursor.execute("ALTER TABLE users ADD COLUMN face_label INTEGER UNIQUE")
                print("Added 'face_label' column to 'users' table.")

            # Create attendance table
            cursor.execute('''
                CREATE TABLE IF NOT EXISTS attendance (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    student_id TEXT NOT NULL,
                    name TEXT NOT NULL,
                    check_in_time TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    rfid_match_status TEXT NOT NULL,
                    face_match_status TEXT NOT NULL,
                    confidence REAL,
                    scanned_rfid_uid_hex TEXT,  -- New column for storing scanned RFID UID
                    overall_status TEXT NOT NULL, -- New column for overall status
                    FOREIGN KEY (student_id) REFERENCES users (student_id) ON DELETE CASCADE
                )
            ''')
            print("Table 'attendance' checked/created.")

            # Check and add scanned_rfid_uid_hex column to attendance table if it doesn't exist
            cursor.execute("PRAGMA table_info(attendance)")
            attendance_columns = [col[1] for col in cursor.fetchall()]
            if 'scanned_rfid_uid_hex' not in attendance_columns:
                cursor.execute("ALTER TABLE attendance ADD COLUMN scanned_rfid_uid_hex TEXT")
                print("Added 'scanned_rfid_uid_hex' column to 'attendance' table.")
            if 'overall_status' not in attendance_columns:
                cursor.execute("ALTER TABLE attendance ADD COLUMN overall_status TEXT NOT NULL DEFAULT 'unknown'") # Added default for safety
                print("Added 'overall_status' column to 'attendance' table.")
            
            conn.commit()
            print("Database initialization successful and tables confirmed.")
        except sqlite3.Error as e:
            print(f"ERROR: Database initialization failed! SQLite error: {e}")
            print(f"Ensure that the program has write permissions in the directory where '{self.database_path}' is located.")
        except Exception as e:
            print(f"ERROR: An unexpected error occurred during database initialization: {e}")
        finally:
            if conn:
                conn.close()

    def _load_labels_and_names(self):
        """Loads existing face labels (label to student_id) and names (student_id to name)."""
        if os.path.exists(self.labels_path):
            try:
                with open(self.labels_path, 'rb') as f:
                    data = pickle.load(f)
                    self.label_map = data.get('label_map', {})
                    self.name_map = data.get('name_map', {})
                    
                self._populate_names_from_db()

                if self.label_map:
                    self.next_label = max(self.label_map.keys()) + 1 
                else:
                    self.next_label = 0

                print(f"Loaded {len(self.label_map)} existing face labels and {len(self.name_map)} names.")
            except Exception as e:
                print(f"Error loading labels/names pickle: {e}. Starting fresh label map.")
                self.label_map = {}
                self.name_map = {}
                self.next_label = 0
        
        else:
            self._populate_names_from_db()
            if self.label_map:
                self.next_label = max(self.label_map.keys()) + 1
            else:
                self.next_label = 0

    def _populate_names_from_db(self):
        """Populates name_map from the database for existing users."""
        conn = None
        try:
            conn = sqlite3.connect(self.database_path)
            cursor = conn.cursor()
            cursor.execute('SELECT student_id, name, face_label FROM users')
            users = cursor.fetchall()
            for student_id, name, face_label in users:
                self.name_map[student_id] = name
                if face_label is not None:
                    self.label_map[face_label] = student_id
        except sqlite3.Error as e:
            print(f"Error populating names from database: {e}")
        finally:
            if conn:
                conn.close()

    def _save_labels_and_names(self):
        """Saves face label mapping (numeric label to student_id) and names (student_id to name) to a pickle file."""
        try:
            data = {
                'label_map': self.label_map,
                'name_map': self.name_map
            }
            with open(self.labels_path, 'wb') as f:
                pickle.dump(data, f)
            print("Face label and name maps saved.")
        except Exception as e:
            print(f"Error saving labels/names pickle: {e}")

    def _load_model(self):
        """Loads the pre-trained face recognition model."""
        if self.recognizer and os.path.exists(self.model_path):
            try:
                self.recognizer.read(self.model_path)
                print("Existing face recognition model loaded successfully!")
            except cv2.error as e:
                print(f"Could not load existing face model: {e}. Model might be invalid or no data to train yet.")
            except Exception as e:
                print(f"An unexpected error occurred while loading model: {e}")
        elif self.recognizer:
            print("No existing face model found to load.")

    def _get_user_name_by_id(self, student_id):
        """Retrieves user name by student ID, preferring cache then DB."""
        if student_id in self.name_map:
            return self.name_map[student_id]
        
        conn = None
        try:
            conn = sqlite3.connect(self.database_path)
            cursor = conn.cursor()
            cursor.execute('SELECT name FROM users WHERE student_id = ?', (student_id,))
            result = cursor.fetchone()
            if result:
                name = result[0]
                self.name_map[student_id] = name
                return name
        except sqlite3.Error as e:
            print(f"Error getting user name from DB: {e}")
        finally:
            if conn:
                conn.close()
        return "Unknown User"

    def _get_student_id_by_face_label(self, label):
        """Retrieves student ID by face label, preferring cache."""
        if label in self.label_map:
            return self.label_map[label]
        
        conn = None
        try:
            conn = sqlite3.connect(self.database_path)
            cursor = conn.cursor()
            cursor.execute('SELECT student_id FROM users WHERE face_label = ?', (label,))
            result = cursor.fetchone()
            if result:
                student_id = result[0]
                self.label_map[label] = student_id
                return student_id
        except sqlite3.Error as e:
            print(f"Error getting student_id by face label from DB: {e}")
        finally:
            if conn:
                conn.close()
        return "UNKNOWN"

    def _save_user_to_db(self, student_id, name, rfid_uid_hex=None, face_label=None):
        """Inserts or updates user information in the database."""
        conn = None
        try:
            conn = sqlite3.connect(self.database_path)
            cursor = conn.cursor()
            
            cursor.execute('SELECT id FROM users WHERE student_id = ?', (student_id,))
            existing_user = cursor.fetchone()

            if existing_user:
                update_query = '''
                    UPDATE users
                    SET name = ?,
                        rfid_uid_hex = COALESCE(?, rfid_uid_hex),
                        face_label = COALESCE(?, face_label)
                    WHERE student_id = ?'''
                cursor.execute(update_query, (name, rfid_uid_hex, face_label, student_id))
                print(f"Updated user {name} (ID: {student_id}) in database.")
            else:
                insert_query = '''
                    INSERT INTO users (student_id, name, rfid_uid_hex, face_label)
                    VALUES (?, ?, ?, ?)
                '''
                cursor.execute(insert_query, (student_id, name, rfid_uid_hex, face_label))
                print(f"Registered new user {name} (ID: {student_id}) in database.")
            
            conn.commit()
        except sqlite3.IntegrityError as e:
            if "UNIQUE constraint failed: users.rfid_uid_hex" in str(e):
                print(f"Error: RFID UID '{rfid_uid_hex}' is already registered to another user.")
            elif "UNIQUE constraint failed: users.face_label" in str(e):
                print(f"Error: Face label '{face_label}' is already assigned to another user. This indicates a logic error in label assignment.")
            else:
                print(f"Database integrity error: {e}")
            return False
        except sqlite3.Error as e:
            print(f"Database error saving user {student_id}: {e}")
            return False
        finally:
            if conn:
                conn.close()
        return True

    def _capture_faces(self, student_id, name, num_samples=1000): # Changed default to 1000
        """Captures multiple face images for a user for training."""
        print(f"\n=== Face Capture for {name} (ID: {student_id}) ===")
        print(f"Capturing {num_samples} face samples...")
        print("Look at the camera, move your head slightly for different angles, and ensure good lighting.")
        print("Press 'q' to quit early or wait for automatic completion.")
        
        cap = cv2.VideoCapture(0)
        if not cap.isOpened():
            print("Error: Could not open camera. Please check if camera is connected and not in use.")
            return False
        
        cap.set(cv2.CAP_PROP_FRAME_WIDTH, 640)
        cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)
        
        user_face_dir = os.path.join(self.dataset_path, student_id)
        if not os.path.exists(user_face_dir):
            os.makedirs(user_face_dir)
        
        count = 0
        start_time = time.time()
        
        while count < num_samples:
            ret, frame = cap.read()
            if not ret:
                print("Failed to capture frame from camera.")
                break
            
            gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
            faces = self.face_cascade.detectMultiScale(gray, scaleFactor=1.1, minNeighbors=5, minSize=(100, 100))
            
            display_frame = frame.copy()
            
            if len(faces) > 0:
                (x, y, w, h) = max(faces, key=lambda rect: rect[2] * rect[3])
                
                cv2.rectangle(display_frame, (x, y), (x+w, y+h), (0, 255, 0), 2)
                
                face_region = gray[y:y+h, x:x+w]
                face_resized = cv2.resize(face_region, (100, 100))
                
                img_filename = f"{student_id}_{count:04d}.jpg"
                img_path = os.path.join(user_face_dir, img_filename)
                cv2.imwrite(img_path, face_resized)
                
                count += 1
                
                elapsed_time = time.time() - start_time
                cv2.putText(display_frame, f"Capturing: {name} ({count}/{num_samples})", 
                            (10, 30), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 255, 0), 2)
                cv2.putText(display_frame, f"Time: {elapsed_time:.1f}s", 
                            (10, 60), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 255, 0), 2)
            else:
                cv2.putText(display_frame, "No face detected!", (10, 30), 
                            cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 0, 255), 2)
            
            cv2.imshow(f'Face Capture - {name}', display_frame)
            
            if cv2.waitKey(1) & 0xFF == ord('q'):
                print("Face capture cancelled by user.")
                break
            
            # Removed time.sleep(0.05) to reduce delay
        
        cap.release()
        cv2.destroyAllWindows()
        
        final_elapsed_time = time.time() - start_time
        if count == 0:
            print("No face samples were captured.")
            return False
        elif count < num_samples:
            print(f"Warning: Only captured {count} face samples (out of {num_samples} requested) in {final_elapsed_time:.1f} seconds.")
        else:
            print(f"Successfully captured {count} face samples for {name} in {final_elapsed_time:.1f} seconds.")
        
        return True

    def train_face_model(self):
        """Trains the LBPH face recognition model with all captured faces."""
        if not self.recognizer:
            print("Face recognizer not available. Cannot train model.")
            return False
            
        print("\n=== Training Face Recognition Model ===")
        
        faces = []
        labels = []
        
        student_id_to_label = {v: k for k, v in self.label_map.items()}

        if not student_id_to_label:
            print("No users with assigned face labels found for training.")
            return False

        for student_id_dir in os.listdir(self.dataset_path):
            user_path = os.path.join(self.dataset_path, student_id_dir)
            
            if not os.path.isdir(user_path) or student_id_dir not in student_id_to_label:
                continue

            current_label = student_id_to_label[student_id_dir]
            
            for img_file in os.listdir(user_path):
                if img_file.endswith(('.jpg', '.jpeg', '.png')):
                    img_path = os.path.join(user_path, img_file)
                    try:
                        face_img = cv2.imread(img_path, cv2.IMREAD_GRAYSCALE)
                        if face_img is not None:
                            if face_img.shape[0] != 100 or face_img.shape[1] != 100:
                                face_img = cv2.resize(face_img, (100, 100))
                            faces.append(face_img)
                            labels.append(current_label)
                        else:
                            print(f"Warning: Could not read image file: {img_path}")
                    except Exception as e:
                        print(f"Error loading image {img_path}: {e}")
        
        if len(faces) == 0:
            print("No valid face data found for training! Please capture faces first.")
            return False
        
        print(f"Training with {len(faces)} face samples from {len(set(labels))} users...")
        
        try:
            self.recognizer.train(faces, np.array(labels))
            self.recognizer.save(self.model_path)
            self._save_labels_and_names()
            print("Face recognition model trained and saved successfully!")
            return True
        except cv2.error as e:
            print(f"Error during model training (OpenCV error): {e}")
            print("This might happen if there's only one user registered, or if all samples belong to the same person and the algorithm requires more distinct classes.")
            return False
        except Exception as e:
            print(f"An unexpected error occurred during training: {e}")
            return False

    def register_new_user(self, initial_rfid_uid=None): # Added optional parameter
        """Registers a new user, including RFID scan and face capture."""
        print("\n=== New User Registration ===")
        
        student_id = input("Enter **Student ID**: ").strip().upper()
        if not student_id:
            print("Student ID cannot be empty! Registration cancelled.")
            return

        name = input("Enter **Student Name**: ").strip()
        if not name:
            print("Student Name cannot be empty! Registration cancelled.")
            return

        conn = None
        existing_rfid_uid_db = None # Renamed to avoid conflict with initial_rfid_uid
        existing_face_label = None

        try:
            conn = sqlite3.connect(self.database_path)
            cursor = conn.cursor()
            cursor.execute('SELECT name, rfid_uid_hex, face_label FROM users WHERE student_id = ?', (student_id,))
            existing_user_data = cursor.fetchone()
        except sqlite3.Error as e:
            print(f"Database error checking existing user: {e}")
            return
        finally:
            if conn:
                conn.close()

        if existing_user_data:
            existing_name, existing_rfid_uid_db, existing_face_label = existing_user_data
            print(f"User **{student_id}** (Name: **{existing_name}**) already exists.")
            overwrite = input("Do you want to **update** their information and recapture faces? (y/n): ").lower()
            if overwrite != 'y':
                print("Registration cancelled.")
                return
        
        num_samples_input = input(f"Enter number of face photos to capture (default: {self._capture_faces.__defaults__[0]}): ").strip()
        num_samples = self._capture_faces.__defaults__[0] # Use the default value defined in _capture_faces
        if num_samples_input.isdigit():
            num_samples = int(num_samples_input)
            if num_samples <= 0:
                print(f"Number of samples must be positive. Using default {self._capture_faces.__defaults__[0]}.")
                num_samples = self._capture_faces.__defaults__[0]
        else:
            print(f"Invalid input for number of photos. Using default {self._capture_faces.__defaults__[0]}.")


        # --- RFID Scan ---
        print("\n--- RFID Card Scan ---")
        rfid_data_to_save = {'uid_hex': None}

        if initial_rfid_uid:
            rfid_data_to_save['uid_hex'] = initial_rfid_uid
            print(f"Using pre-scanned RFID UID: {initial_rfid_uid}")
            # Still check for duplicates, but for the provided UID
            conn = None
            try:
                conn = sqlite3.connect(self.database_path)
                cursor = conn.cursor()
                cursor.execute('SELECT student_id, name FROM users WHERE rfid_uid_hex = ? AND student_id != ?',
                               (initial_rfid_uid, student_id))
                duplicate_rfid_user = cursor.fetchone()
                if duplicate_rfid_user:
                    print(f"Error: This RFID card (UID: {initial_rfid_uid}) is already assigned to **{duplicate_rfid_user[1]}** (ID: **{duplicate_rfid_user[0]}**).")
                    print("Please use a different card or unassign it from the other user first.")
                    print("Registration cancelled.")
                    return
            except sqlite3.Error as e:
                print(f"Database error checking RFID UID: {e}")
                return
            finally:
                if conn:
                    conn.close()
        else: # If no initial_rfid_uid, then proceed with scanning
            if self.rfid_reader.connect():
                print("Please place the ID card on the RFID reader for registration...")
                rfid_data_scanned = self.rfid_reader.scan_card_data(timeout_duration=10)
                self.rfid_reader.disconnect()

                if rfid_data_scanned:
                    rfid_data_to_save = rfid_data_scanned
                    print(f"✓ RFID Card scanned successfully! UID: {rfid_data_to_save['uid_hex']}")
                    conn = None
                    try:
                        conn = sqlite3.connect(self.database_path)
                        cursor = conn.cursor()
                        cursor.execute('SELECT student_id, name FROM users WHERE rfid_uid_hex = ? AND student_id != ?', 
                                    (rfid_data_to_save['uid_hex'], student_id))
                        duplicate_rfid_user = cursor.fetchone()
                        if duplicate_rfid_user:
                            print(f"Error: This RFID card (UID: {rfid_data_to_save['uid_hex']}) is already assigned to **{duplicate_rfid_user[1]}** (ID: **{duplicate_rfid_user[0]}**).")
                            print("Please use a different card or unassign it from the other user first.")
                            print("Registration cancelled.")
                            return
                    except sqlite3.Error as e:
                        print(f"Database error checking RFID UID: {e}")
                        return
                    finally:
                        if conn:
                            conn.close()
                else:
                    use_without_rfid = input("RFID scan failed. Continue registration without linking RFID? (y/n): ").lower()
                    if use_without_rfid != 'y':
                        print("Registration cancelled.")
                        return
                    print("Proceeding without RFID linkage.")
            else:
                use_without_rfid = input("RFID reader connection failed. Continue registration without linking RFID? (y/n): ").lower()
                if use_without_rfid != 'y':
                    print("Registration cancelled.")
                    return
                print("Proceeding without RFID linkage.")

        # --- Face Capture ---
        print("\n--- Face Capture ---")
        face_captured_successfully = self._capture_faces(student_id, name, num_samples=num_samples)

        if not face_captured_successfully:
            print("Face capture failed or was cancelled. User not fully registered.")
            return

        assigned_face_label = None
        current_numeric_label_for_student = next((k for k, v in self.label_map.items() if v == student_id), None)
        
        if current_numeric_label_for_student is None:
            assigned_face_label = self.next_label
            self.label_map[assigned_face_label] = student_id
            self.next_label += 1
        else:
            assigned_face_label = current_numeric_label_for_student
            if self.label_map:
                self.next_label = max(self.label_map.keys()) + 1

        self.name_map[student_id] = name

        # --- Save User Data to Database ---
        print("\n--- Saving User Data ---")
        if not self._save_user_to_db(student_id, name, rfid_uid_hex=rfid_data_to_save['uid_hex'], face_label=assigned_face_label):
            print("Failed to save user information to database. Registration incomplete.")
            return

        # --- Train Model ---
        print("\n--- Training Face Model ---")
        if self.train_face_model():
            print("\n**Face registration and model training completed successfully!**")
            print(f"User **{name}** (ID: **{student_id}**) has been registered/updated.")
            if rfid_data_to_save['uid_hex']:
                print(f"RFID UID: {rfid_data_to_save['uid_hex']} linked to account.")
        else:
            print("\n**Warning: Model training failed. Face recognition for this user might not work.**")

    def recognize_and_mark_attendance(self, min_confidence=30):
        """
        Implements an automatic attendance monitoring system:
        1. Continuously scans for RFID.
        2. If RFID is found and matches a registered user, automatically proceeds to face verification.
        3. If both RFID and Face verify, marks attendance as 'present'.
        4. If RFID is found but not registered, asks to register a new user.
        5. Logs status for all attempts.
        """
        if not self.recognizer:
            print("Face recognizer not available. Cannot perform attendance.")
            return

        if not os.path.exists(self.model_path):
            print("Face model not found! Please register users and train the model first (Option 1 then Option 2).")
            return
        try:
            self.recognizer.read(self.model_path)
            print("Face recognition model loaded for attendance.")
        except cv2.error as e:
            print(f"Error loading face recognition model: {e}")
            print("The model file might be corrupted or empty. Please try the following:")
            print(f"  1. Ensure you have registered at least one user and captured their faces (Menu Option 1).")
            print(f"  2. Re-train the face recognition model (Menu Option 2).")
            print(f"  3. If the problem persists, you might need to manually delete the file '{self.model_path}' and then re-train.")
            return
        except Exception as e:
            print(f"An unexpected error occurred while loading the model: {e}")
            return

        print("\n=== Automatic Attendance Monitoring Started ===")
        print(f"Face confidence threshold: >={min_confidence:.1f}%.")
        print("System is continuously monitoring. Press 'q' in the camera window to stop.")

        cap = cv2.VideoCapture(0)
        if not cap.isOpened():
            print("Error: Could not open camera. Please ensure it's connected and not in use. Exiting monitoring.")
            return

        last_marked_student_id = None
        last_marked_time = 0
        DEBOUNCE_INTERVAL_SECONDS = 10 # Mark attendance for the same person only every 10 seconds
        FACE_HOLD_REQUIRED_SECONDS = 1 # Face must be held for 1 second for confirmation
        RFID_SCAN_TIMEOUT = 3 # Shorter timeout for continuous polling

        while True:
            # Always display the main monitoring window
            ret, frame = cap.read()
            if not ret:
                print("Failed to grab frame during attendance. Attempting to re-open camera...")
                cap.release()
                cap = cv2.VideoCapture(0)
                if not cap.isOpened():
                    print("Could not re-open camera. Exiting monitoring.")
                    break
                continue

            display_frame = frame.copy()
            current_time_str = datetime.now().strftime("%H:%M:%S")
            cv2.putText(display_frame, f"Time: {current_time_str}", (display_frame.shape[1] - 150, 30),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.7, (255, 255, 0), 2, cv2.LINE_AA)
            cv2.putText(display_frame, "Scanning for RFID...", (10, 30),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 255, 255), 2, cv2.LINE_AA)
            cv2.imshow('Attendance System', display_frame)
            key = cv2.waitKey(1) & 0xFF
            if key == ord('q'):
                print("Attendance monitoring stopped by user.")
                break # Exit main monitoring loop

            # --- RFID Scan Attempt ---
            scanned_rfid_uid = None
            rfid_match_status = "failed"
            linked_user_info = None # {'student_id': ..., 'name': ..., 'rfid_uid_hex': ...}

            rfid_available = self.rfid_reader.connect()
            if rfid_available:
                rfid_data = self.rfid_reader.scan_card_data(timeout_duration=RFID_SCAN_TIMEOUT)
                self.rfid_reader.disconnect()

                if rfid_data and rfid_data['uid_hex']:
                    scanned_rfid_uid = rfid_data['uid_hex']
                    conn = None
                    try:
                        conn = sqlite3.connect(self.database_path)
                        cursor = conn.cursor()
                        cursor.execute('SELECT student_id, name, rfid_uid_hex FROM users WHERE rfid_uid_hex = ?', (scanned_rfid_uid,))
                        db_user = cursor.fetchone()
                        if db_user:
                            linked_user_info = {'student_id': db_user[0], 'name': db_user[1], 'rfid_uid_hex': db_user[2]}
                            rfid_match_status = "matched"
                            print(f"RFID {scanned_rfid_uid} matched to {linked_user_info['name']}. Proceeding to face verification.")
                        else:
                            rfid_match_status = "unmatched"
                            print(f"Unknown RFID UID detected: {scanned_rfid_uid}")
                    except sqlite3.Error as e:
                        print(f"Database error during RFID lookup: {e}")
                        rfid_match_status = "db_error"
                    finally:
                        if conn: conn.close()
                else:
                    # No RFID card detected in this cycle, continue to next iteration
                    time.sleep(0.5) # Short pause before next RFID scan attempt in loop
                    continue 
            else:
                # RFID reader not available, continue to next iteration
                print("RFID reader not connected. Attempting face-only detection (if configured for fallback).")
                # For this implementation, we will only proceed if an RFID is first scanned.
                # If RFID is consistently unavailable, the user can restart or fix reader.
                time.sleep(1) # Pause before next check
                continue

            # --- RFID Processed: Now handle scenarios ---
            if rfid_match_status == "matched":
                # RFID matched, proceed to automatic face verification for this user
                face_status_final = "failed"
                face_verified_id = None
                face_verified_name = None
                face_verified_confidence = None

                print(f"Starting face verification for {linked_user_info['name']} (ID: {linked_user_info['student_id']})...")
                cv2.destroyAllWindows() # Close main window to ensure new one pops up cleanly
                
                # Re-engage OpenCV event loop (hack for consistent window pop-up)
                temp_blank_frame = np.zeros((200, 400, 3), dtype=np.uint8)
                cv2.putText(temp_blank_frame, "Verifying Face...", (50, 100),
                            cv2.FONT_HERSHEY_SIMPLEX, 1, (255, 255, 255), 2, cv2.LINE_AA)
                cv2.imshow('Face Verification Window', temp_blank_frame)
                cv2.waitKey(1) # Important for window to draw
                time.sleep(0.1) # Small pause

                face_verification_start_time = time.time()
                while (time.time() - face_verification_start_time) < 10: # Max 10 seconds for face verification
                    ret_face, frame_face = cap.read()
                    if not ret_face:
                        print("Failed to get frame during face verification. Skipping.")
                        time.sleep(0.1)
                        continue

                    display_frame_face = frame_face.copy()
                    gray_face = cv2.cvtColor(frame_face, cv2.COLOR_BGR2GRAY)
                    faces_in_frame = self.face_cascade.detectMultiScale(gray_face, scaleFactor=1.1, minNeighbors=5, minSize=(100, 100))

                    status_text_face = "Place your face in front of camera..."
                    status_color_face = (255, 255, 0) # Yellow

                    if len(faces_in_frame) > 0:
                        (x_face, y_face, w_face, h_face) = max(faces_in_frame, key=lambda rect: rect[2] * rect[3])
                        face_roi_processed = cv2.resize(gray_face[y_face:y_face+h_face, x_face:x_face+w_face], (100, 100)).astype(np.uint8)

                        if face_roi_processed.size == 0 or face_roi_processed.sum() == 0 or np.std(face_roi_processed) < 5.0:
                            status_text_face = "Invalid Face Data"
                            status_color_face = (0, 0, 255)
                            # Reset hold state if face data is bad
                            face_verified_id = None
                            face_verified_name = None
                            face_verified_confidence = None
                            face_verification_start_time = time.time() # Restart hold timer
                        else:
                            try:
                                label_face, confidence_face = self.recognizer.predict(face_roi_processed)
                                current_confidence_face = 100 - confidence_face
                                detected_student_id_face = self._get_student_id_by_face_label(label_face)

                                # Check if detected face matches the RFID-linked user AND confidence is high
                                if detected_student_id_face == linked_user_info['student_id'] and current_confidence_face >= min_confidence:
                                    elapsed_hold = time.time() - face_verification_start_time
                                    remaining_hold = max(0, FACE_HOLD_REQUIRED_SECONDS - elapsed_hold)
                                    
                                    status_text_face = f"CONFIRMED: {linked_user_info['name']} ({current_confidence_face:.1f}%) HOLD: {remaining_hold:.1f}s"
                                    status_color_face = (0, 255, 0) # Green

                                    if remaining_hold <= 0:
                                        face_verified_id = linked_user_info['student_id']
                                        face_verified_name = linked_user_info['name']
                                        face_verified_confidence = current_confidence_face
                                        face_status_final = "matched"
                                        print(f"Face confirmed for {face_verified_name}. Both RFID and Face verified.")
                                        break # Exit face verification loop
                                else:
                                    # Face does not match linked user or low confidence
                                    status_text_face = f"Face Mismatch/Unknown! ({self._get_user_name_by_id(detected_student_id_face) if detected_student_id_face != 'UNKNOWN' else 'Unknown'})"
                                    status_color_face = (0, 0, 255) # Red
                                    # Reset hold state
                                    face_verified_id = None
                                    face_verified_name = None
                                    face_verified_confidence = None
                                    face_verification_start_time = time.time() # Restart hold timer
                            except cv2.error as e:
                                print(f"OpenCV prediction error: {e}. Resetting face hold.")
                                status_text_face = "Prediction Error"
                                status_color_face = (0, 0, 255)
                                face_verified_id = None
                                face_verified_name = None
                                face_verified_confidence = None
                                face_verification_start_time = time.time() # Restart hold timer
                            except Exception as e:
                                print(f"An unexpected error during face prediction: {e}. Resetting face hold.")
                                status_text_face = "Error in Face Rec"
                                status_color_face = (0, 0, 255)
                                face_verified_id = None
                                face_verified_name = None
                                face_verified_confidence = None
                                face_verification_start_time = time.time() # Restart hold timer
                    else: # No faces detected in the ROI
                        status_text_face = "No Face Detected"
                        status_color_face = (255, 255, 0) # Yellow
                        face_verified_id = None
                        face_verified_name = None
                        face_verified_confidence = None
                        face_verification_start_time = time.time() # Reset hold timer

                    cv2.rectangle(display_frame_face, (x_face, y_face), (x_face+w_face, y_face+h_face), status_color_face, 2)
                    cv2.putText(display_frame_face, status_text_face, (x_face, y_face-10), cv2.FONT_HERSHEY_SIMPLEX, 0.8, status_color_face, 2, cv2.LINE_AA)
                    cv2.putText(display_frame_face, f"Time Left: {max(0, int(10 - (time.time() - face_verification_start_time)))}s",
                                (10, display_frame_face.shape[0] - 30), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (255, 255, 255), 2, cv2.LINE_AA)
                    cv2.imshow('Face Verification Window', display_frame_face)

                    key_face_verify = cv2.waitKey(1) & 0xFF
                    if key_face_verify == ord('q'):
                        print("Face verification cancelled by user.")
                        break # Exit face verification loop

                    time.sleep(0.01) # Small delay for frame processing

                cv2.destroyWindow('Face Verification Window') # Close the verification window

                # After face verification loop ends
                if face_status_final == "matched":
                    overall_status = "present"
                    method = "RFID+Face Verified"
                    # Debounce and mark attendance
                    if (face_verified_id != last_marked_student_id or \
                       (time.time() - last_marked_time) > DEBOUNCE_INTERVAL_SECONDS):
                        self._mark_attendance(face_verified_id, face_verified_name, method,
                                              rfid_match_status, face_status_final, face_verified_confidence,
                                              linked_user_info['rfid_uid_hex'], overall_status)
                        last_marked_student_id = face_verified_id
                        last_marked_time = time.time()
                    else:
                        print(f"Attendance for {face_verified_name} recently marked. Debouncing.")
                else:
                    # Face verification failed after RFID match
                    overall_status = "absent (Face Mismatch)"
                    method = "RFID Found, Face Failed"
                    self._mark_attendance(linked_user_info['student_id'], linked_user_info['name'], method,
                                          rfid_match_status, "failed", None, linked_user_info['rfid_uid_hex'], overall_status)
                    print(f"Face verification failed for {linked_user_info['name']}. Attendance not marked as present.")

            elif rfid_match_status == "unmatched":
                # RFID detected but not in database, ask to register new user
                print(f"RFID {scanned_rfid_uid} is not registered.")
                # Ensure OpenCV windows are handled before asking input
                cv2.destroyAllWindows()
                cap.release() # Release camera before blocking input
                
                new_reg_prompt = input(f"Unknown RFID UID '{scanned_rfid_uid}' detected. Do you want to register a NEW USER with this RFID? (y/n): ").strip().lower()
                
                cap = cv2.VideoCapture(0) # Re-open camera
                if not cap.isOpened():
                    print("Error: Could not re-open camera after input. Exiting monitoring.")
                    break # Exit main loop if camera fails

                if new_reg_prompt == 'y':
                    print(f"Initiating new user registration for RFID: {scanned_rfid_uid}")
                    self.register_new_user(initial_rfid_uid=scanned_rfid_uid) # Pass the scanned RFID UID
                    # No attendance record marked here, as it's a new registration process
                else:
                    print("New user registration skipped. Unknown RFID will be ignored.")
                    # No attendance record marked here as no user is identified/registered
            
            time.sleep(0.5) # Short pause before next cycle in the main loop

        cap.release()
        cv2.destroyAllWindows()
        if self.rfid_reader.serial_connection and self.rfid_reader.serial_connection.is_open:
            self.rfid_reader.disconnect()
        print("\nAttendance monitoring session ended.")

    # Modified _mark_attendance to accept overall_status and scanned_rfid_uid_hex
    def _mark_attendance(self, student_id, name, method, rfid_status, face_status, confidence, scanned_rfid_uid_hex, overall_status):
        """Records attendance in the database, including overall_status."""
        conn = None
        try:
            conn = sqlite3.connect(self.database_path)
            cursor = conn.cursor()
            cursor.execute('''
                INSERT INTO attendance (student_id, name, check_in_time, rfid_match_status, face_match_status, confidence, scanned_rfid_uid_hex, overall_status)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ''', (student_id, name, datetime.now().strftime("%Y-%m-%d %H:%M:%S"), rfid_status, face_status, confidence, scanned_rfid_uid_hex, overall_status))
            conn.commit()
            print(f"Attendance marked for **{name}** (ID: **{student_id}**) - Overall: **{overall_status}** via **{method}**.")
        except sqlite3.Error as e:
            print(f"Error marking attendance for {student_id}: {e}")
        finally:
            if conn:
                conn.close()

    def view_attendance_records(self):
        """Displays all attendance records."""
        print("\n=== All Attendance Records ===")
        conn = None
        try:
            conn = sqlite3.connect(self.database_path)
            cursor = conn.cursor()
            # Select overall_status as well
            cursor.execute('SELECT student_id, name, check_in_time, rfid_match_status, face_match_status, confidence, scanned_rfid_uid_hex, overall_status FROM attendance ORDER BY check_in_time DESC')
            records = cursor.fetchall()
            
            if not records:
                print("No attendance records found.")
                return

            # Added 'Overall Status' column header
            print(f"{'Student ID':<15} {'Name':<20} {'Check-in Time':<25} {'RFID Status':<15} {'Face Status':<15} {'Confidence':<12} {'Scanned RFID':<15} {'Overall Status':<15}")
            print("-" * 155) # Adjusted line length
            for rec in records:
                confidence_str = f"{rec[5]:.1f}%" if rec[5] is not None else "N/A"
                scanned_rfid_str = rec[6] if rec[6] else "N/A"
                overall_status_str = rec[7] if rec[7] else "N/A" # Get overall_status
                print(f"{rec[0]:<15} {rec[1]:<20} {rec[2]:<25} {rec[3]:<15} {rec[4]:<15} {confidence_str:<12} {scanned_rfid_str:<15} {overall_status_str:<15}")
        except sqlite3.Error as e:
            print(f"Error viewing attendance records: {e}")
        finally:
            if conn:
                conn.close()

    def list_registered_users(self):
        """Lists all registered users from the database."""
        print("\n=== All Registered Users ===")
        conn = None
        try:
            conn = sqlite3.connect(self.database_path)
            cursor = conn.cursor()
            cursor.execute('SELECT student_id, name, rfid_uid_hex, face_label FROM users ORDER BY student_id ASC')
            users = cursor.fetchall()

            if not users:
                print("No users registered yet.")
                return

            print(f"{'Student ID':<15} {'Name':<25} {'RFID UID (Hex)':<20} {'Face Label':<10}")
            print("-" * 70)
            for user in users:
                rfid_uid = user[2] if user[2] else "N/A"
                face_label = user[3] if user[3] is not None else "N/A"
                print(f"{user[0]:<15} {user[1]:<25} {rfid_uid:<20} {str(face_label):<10}")
        except sqlite3.Error as e:
            print(f"Error listing registered users: {e}")
        finally:
            if conn:
                conn.close()

    def _delete_specific_user(self):
        """Deletes a single user, their associated face data, and records from the database."""
        print("\n--- Delete Specific User ---")
        student_id_to_delete = input("Enter the **Student ID** of the user to delete: ").strip().upper()
        if not student_id_to_delete:
            print("Student ID cannot be empty. Deletion cancelled.")
            return

        conn = None
        user_name = None
        face_label_to_delete = None
        try:
            conn = sqlite3.connect(self.database_path)
            cursor = conn.cursor()
            cursor.execute('SELECT name, face_label FROM users WHERE student_id = ?', (student_id_to_delete,))
            user_data = cursor.fetchone()

            if not user_data:
                print(f"User with Student ID **{student_id_to_delete}** not found.")
                return
            
            user_name, face_label_to_delete = user_data
            
            confirm = input(f"Are you sure you want to delete user **{user_name}** (ID: **{student_id_to_delete}**)? This action is irreversible. (y/n): ").lower()
            if confirm != 'y':
                print("User deletion cancelled.")
                return

            # 1. Delete user from database (attendance records will cascade delete due to FOREIGN KEY ON DELETE CASCADE)
            cursor.execute('DELETE FROM users WHERE student_id = ?', (student_id_to_delete,))
            conn.commit()
            print(f"User **{user_name}** and their attendance records deleted from database.")

            # 2. Delete face data directory
            user_face_dir = os.path.join(self.dataset_path, student_id_to_delete)
            if os.path.exists(user_face_dir):
                try:
                    shutil.rmtree(user_face_dir)
                    print(f"Face data directory '{user_face_dir}' deleted.")
                except OSError as e:
                    print(f"Error deleting face data directory '{user_face_dir}': {e}")
            else:
                print(f"No face data directory found for {student_id_to_delete}.")

            # 3. Update in-memory label and name maps
            if student_id_to_delete in self.name_map:
                del self.name_map[student_id_to_delete]
            
            if face_label_to_delete is not None and face_label_to_delete in self.label_map:
                del self.label_map[face_label_to_delete]
            
            self._save_labels_and_names() # Save updated maps to pickle

            print("\n**User deletion complete.**")
            print("It is highly recommended to **re-train the face recognition model** (Option 2) after deleting a user to ensure optimal performance.")

        except sqlite3.Error as e:
            print(f"Database error during user deletion: {e}")
        except Exception as e:
            print(f"An unexpected error occurred during user deletion: {e}")
        finally:
            if conn:
                conn.close()

    def _delete_all_users(self):
        """Deletes all users, their associated face data, and all records from the database."""
        print("\n--- Delete ALL Users ---")
        confirm = input("Are you absolutely sure you want to delete ALL users? This will delete ALL user data, ALL face data, and ALL attendance records. This action is irreversible. (y/n): ").lower()
        if confirm != 'y':
            print("Deletion of all users cancelled.")
            return

        conn = None
        try:
            conn = sqlite3.connect(self.database_path)
            cursor = conn.cursor()

            # 1. Delete all users from the database.
            # Due to ON DELETE CASCADE, all associated attendance records will also be deleted.
            cursor.execute('DELETE FROM users')
            conn.commit()
            print("✓ All user records and associated attendance records deleted from database.")

            # 2. Delete all face data directories
            if os.path.exists(self.dataset_path):
                try:
                    shutil.rmtree(self.dataset_path)
                    os.makedirs(self.dataset_path) # Recreate empty directory
                    print(f"All face data directories in '{self.dataset_path}' deleted.")
                except OSError as e:
                    print(f"Error deleting all face data directories in '{self.dataset_path}': {e}")
            else:
                print("No face dataset directory found.")

            # 3. Clear in-memory label and name maps and reset next label
            self.label_map = {}
            self.name_map = {}
            self.next_label = 0
            self._save_labels_and_names() # Save empty maps to pickle

            # 4. Clear the trained face model
            if os.path.exists(self.model_path):
                os.remove(self.model_path)
                print(f"Face recognition model '{self.model_path}' deleted.")
            else:
                print("No trained face model found to delete.")

            print("\n**All user data deletion complete.**")
            print("The system is now empty of all user and attendance data. Please register new users.")

        except sqlite3.Error as e:
            print(f"Database error during all user deletion: {e}")
        except Exception as e:
            print(f"An unexpected error occurred during all user deletion: {e}")
        finally:
            if conn:
                conn.close()

    def delete_user_management(self):
        """Provides options for deleting a specific user or all users."""
        print("\n=== User Deletion Options ===")
        print("1. Delete a SPECIFIC user (by Student ID)")
        print("2. Delete ALL users")
        print("3. Cancel")

        choice = input("Enter your choice: ").strip()

        if choice == '1':
            self._delete_specific_user()
        elif choice == '2':
            self._delete_all_users()
        elif choice == '3':
            print("User deletion cancelled.")
        else:
            print("Invalid choice. Operation cancelled.")


    def delete_attendance_records(self):
        """Allows deletion of all or specific attendance records."""
        print("\n=== Delete Attendance Records ===")
        print("1. Delete ALL attendance records")
        print("2. Delete specific attendance records (by Student ID or Date)")
        print("3. Cancel")

        choice = input("Enter your choice: ").strip()

        if choice == '1':
            confirm = input("Are you absolutely sure you want to delete ALL attendance records? This action is irreversible. (y/n): ").lower()
            if confirm == 'y':
                conn = None
                try:
                    conn = sqlite3.connect(self.database_path)
                    cursor = conn.cursor()
                    cursor.execute('DELETE FROM attendance')
                    conn.commit()
                    print("✓ All attendance records deleted successfully.")
                except sqlite3.Error as e:
                    print(f"Error deleting all attendance records: {e}")
                finally:
                    if conn:
                        conn.close()
            else:
                print("Deletion of all attendance records cancelled.")
        elif choice == '2':
            self._delete_specific_attendance_records()
        elif choice == '3':
            print("Attendance record deletion cancelled.")
        else:
            print("Invalid choice. Operation cancelled.")

    def _delete_specific_attendance_records(self):
        """Deletes attendance records based on user-specified criteria (Student ID or Date)."""
        print("\n--- Delete Specific Attendance Records ---")
        print("1. Delete by Student ID")
        print("2. Delete by Date (YYYY-MM-DD)")
        print("3. Cancel")

        criteria_choice = input("Enter your choice: ").strip()

        conn = None
        try:
            conn = sqlite3.connect(self.database_path)
            cursor = conn.cursor()
            
            if criteria_choice == '1':
                student_id = input("Enter the Student ID to delete attendance records for: ").strip().upper()
                if not student_id:
                    print("Student ID cannot be empty. Deletion cancelled.")
                    return
                
                cursor.execute('SELECT COUNT(*) FROM attendance WHERE student_id = ?', (student_id,))
                count = cursor.fetchone()[0]
                if count == 0:
                    print(f"No attendance records found for Student ID: {student_id}.")
                    return
                
                confirm = input(f"Found {count} records for Student ID '{student_id}'. Are you sure you want to delete them? (y/n): ").lower()
                if confirm == 'y':
                    cursor.execute('DELETE FROM attendance WHERE student_id = ?', (student_id,))
                    conn.commit()
                    print(f"✓ {count} attendance records deleted for Student ID: {student_id}.")
                else:
                    print("Deletion by Student ID cancelled.")

            elif criteria_choice == '2':
                date_str = input("Enter the date (YYYY-MM-DD) to delete attendance records for: ").strip()
                try:
                    datetime.strptime(date_str, "%Y-%m-%d") # Validate date format
                except ValueError:
                    print("Invalid date format. Please use %Y-%m-%d. Deletion cancelled.")
                    return

                # Use LIKE to match the date part of the timestamp
                cursor.execute('SELECT COUNT(*) FROM attendance WHERE check_in_time LIKE ? || "%"', (date_str,))
                count = cursor.fetchone()[0]
                if count == 0:
                    print(f"No attendance records found for date: {date_str}.")
                    return
                
                confirm = input(f"Found {count} records for date '{date_str}'. Are you sure you want to delete them? (y/n): ").lower()
                if confirm == 'y':
                    cursor.execute('DELETE FROM attendance WHERE check_in_time LIKE ? || "%"', (date_str,))
                    conn.commit()
                    print(f"✓ {count} attendance records deleted for date: {date_str}.")
                else:
                    print("Deletion by date cancelled.")

            elif criteria_choice == '3':
                print("Deletion of specific records cancelled.")
            else:
                print("Invalid choice. Operation cancelled.")
        
        except sqlite3.Error as e:
            print(f"Database error during specific attendance record deletion: {e}")
        finally:
            if conn:
                conn.close()

    def main_menu(self):
        """Displays the main menu and handles user choices."""
        while True:
            print("\n--- Attendance System Menu ---")
            print("1. Register New User (with RFID & Face)")
            print("2. Train Face Recognition Model (if new faces added)")
            print("3. Start Attendance Monitoring (RFID then Camera Verification)") # Updated menu text
            print("4. View All Attendance Records")
            print("5. List All Registered Users")
            print("6. Delete User") # Now leads to deletion options
            print("7. Delete Attendance Records")
            print("8. Exit")
            
            choice = input("Enter your choice: ").strip()
            
            if choice == '1':
                self.register_new_user()
            elif choice == '2':
                self.train_face_model()
            elif choice == '3':
                self.recognize_and_mark_attendance(min_confidence=30) 
            elif choice == '4':
                self.view_attendance_records()
            elif choice == '5':
                self.list_registered_users()
            elif choice == '6':
                self.delete_user_management() # Call the new management method
            elif choice == '7':
                self.delete_attendance_records()
            elif choice == '8':
                print("Exiting Attendance System. Goodbye!")
                break
            else:
                print("Invalid choice. Please try again.")

if __name__ == "__main__":
    system = AttendanceSystem()
    system.main_menu()
