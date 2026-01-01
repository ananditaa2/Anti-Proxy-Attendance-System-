
import sqlite3
from datetime import datetime

class AttendanceDBManager:
    """
    Manages the SQLite database for the Attendance System.
    Provides functionalities to view, modify, and delete user and attendance records.
    """
    def __init__(self, database_name="attendance_system.db"):
        self.database_path = database_name
        self._check_database_integrity()

    def _get_db_connection(self):
        """Establishes and returns a database connection."""
        try:
            conn = sqlite3.connect(self.database_path)
            conn.row_factory = sqlite3.Row # Allows accessing columns by name
            return conn
        except sqlite3.Error as e:
            print(f"Database connection error: {e}")
            return None

    def _check_database_integrity(self):
        """Ensures necessary tables and columns exist in the database."""
        conn = self._get_db_connection()
        if not conn:
            print("Failed to connect to database for integrity check.")
            return

        cursor = conn.cursor()
        try:
            # Check 'users' table
            cursor.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='users'")
            if not cursor.fetchone():
                print("Table 'users' not found. Re-initializing database (may lose existing data).")
                self._init_database_schema()
                return

            # Check 'attendance' table
            cursor.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='attendance'")
            if not cursor.fetchone():
                print("Table 'attendance' not found. Re-initializing database (may lose existing data).")
                self._init_database_schema()
                return

            # Check for 'rfid_uid_hex' in 'users'
            cursor.execute("PRAGMA table_info(users)")
            user_columns = [col[1] for col in cursor.fetchall()]
            if 'rfid_uid_hex' not in user_columns:
                cursor.execute("ALTER TABLE users ADD COLUMN rfid_uid_hex TEXT UNIQUE")
                print("Added 'rfid_uid_hex' column to 'users' table.")
            if 'face_label' not in user_columns:
                cursor.execute("ALTER TABLE users ADD COLUMN face_label INTEGER UNIQUE")
                print("Added 'face_label' column to 'users' table.")

            # Check for 'scanned_rfid_uid_hex' and 'overall_status' in 'attendance'
            cursor.execute("PRAGMA table_info(attendance)")
            attendance_columns = [col[1] for col in cursor.fetchall()]
            if 'scanned_rfid_uid_hex' not in attendance_columns:
                cursor.execute("ALTER TABLE attendance ADD COLUMN scanned_rfid_uid_hex TEXT")
                print("Added 'scanned_rfid_uid_hex' column to 'attendance' table.")
            if 'overall_status' not in attendance_columns:
                cursor.execute("ALTER TABLE attendance ADD COLUMN overall_status TEXT NOT NULL DEFAULT 'absent'")
                print("Added 'overall_status' column to 'attendance' table.")
            
            conn.commit()
            print("Database integrity check passed.")
        except sqlite3.Error as e:
            print(f"Database integrity check failed: {e}. Attempting to re-initialize schema.")
            self._init_database_schema()
        finally:
            conn.close()

    def _init_database_schema(self):
        """Initializes/re-creates database schema. Use with caution (data loss risk)."""
        conn = self._get_db_connection()
        if not conn: return

        cursor = conn.cursor()
        try:
            print("Re-creating database schema...")
            # Drop tables if they exist to ensure clean slate for re-creation
            cursor.execute("DROP TABLE IF EXISTS attendance")
            cursor.execute("DROP TABLE IF EXISTS users")

            # Create users table
            cursor.execute('''
                CREATE TABLE users (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    student_id TEXT UNIQUE NOT NULL,
                    name TEXT NOT NULL,
                    rfid_uid_hex TEXT UNIQUE,
                    face_label INTEGER UNIQUE,
                    registration_date TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            ''')
            
            # Create attendance table with new columns
            cursor.execute('''
                CREATE TABLE attendance (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    student_id TEXT NOT NULL,
                    name TEXT NOT NULL,
                    check_in_time TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    rfid_match_status TEXT NOT NULL,
                    face_match_status TEXT NOT NULL,
                    confidence REAL,
                    scanned_rfid_uid_hex TEXT,
                    overall_status TEXT NOT NULL DEFAULT 'absent',
                    FOREIGN KEY (student_id) REFERENCES users (student_id) ON DELETE CASCADE
                )
            ''')
            conn.commit()
            print("Database schema initialized successfully.")
        except sqlite3.Error as e:
            print(f"Error initializing database schema: {e}")
        finally:
            conn.close()

    def view_all_users(self):
        """Displays all registered users."""
        conn = self._get_db_connection()
        if not conn: return
        cursor = conn.cursor()
        try:
            cursor.execute('SELECT student_id, name, rfid_uid_hex, face_label, registration_date FROM users ORDER BY student_id ASC')
            users = cursor.fetchall()
            if not users:
                print("\nNo users registered yet.")
                return

            print("\n=== All Registered Users ===")
            print(f"{'Student ID':<15} {'Name':<25} {'RFID UID (Hex)':<20} {'Face Label':<12} {'Reg. Date':<20}")
            print("-" * 90)
            for user in users:
                rfid_uid = user['rfid_uid_hex'] if user['rfid_uid_hex'] else "N/A"
                face_label = user['face_label'] if user['face_label'] is not None else "N/A"
                print(f"{user['student_id']:<15} {user['name']:<25} {rfid_uid:<20} {str(face_label):<12} {user['registration_date']:<20}")
        except sqlite3.Error as e:
            print(f"Error viewing users: {e}")
        finally:
            conn.close()

    def view_all_attendance_records(self):
        """Displays all attendance records."""
        conn = self._get_db_connection()
        if not conn: return
        cursor = conn.cursor()
        try:
            cursor.execute('SELECT student_id, name, check_in_time, rfid_match_status, face_match_status, confidence, scanned_rfid_uid_hex, overall_status FROM attendance ORDER BY check_in_time DESC')
            records = cursor.fetchall()
            if not records:
                print("\nNo attendance records found.")
                return

            print("\n=== All Attendance Records ===")
            print(f"{'Student ID':<15} {'Name':<20} {'Check-in Time':<25} {'RFID Status':<15} {'Face Status':<15} {'Conf.':<7} {'Scanned RFID':<15} {'Overall Status':<15}")
            print("-" * 150)
            for rec in records:
                confidence_str = f"{rec['confidence']:.1f}%" if rec['confidence'] is not None else "N/A"
                scanned_rfid_str = rec['scanned_rfid_uid_hex'] if rec['scanned_rfid_uid_hex'] else "N/A"
                overall_status_str = rec['overall_status'] if rec['overall_status'] else "N/A"
                print(f"{rec['student_id']:<15} {rec['name']:<20} {rec['check_in_time']:<25} {rec['rfid_match_status']:<15} {rec['face_match_status']:<15} {confidence_str:<7} {scanned_rfid_str:<15} {overall_status_str:<15}")
        except sqlite3.Error as e:
            print(f"Error viewing attendance records: {e}")
        finally:
            conn.close()

    def modify_user_details(self):
        """Allows modification of a user's name, RFID UID, or face label."""
        self.view_all_users()
        student_id = input("\nEnter Student ID of the user to modify: ").strip().upper()
        if not student_id:
            print("Student ID cannot be empty. Modification cancelled.")
            return

        conn = self._get_db_connection()
        if not conn: return
        cursor = conn.cursor()
        
        try:
            cursor.execute('SELECT * FROM users WHERE student_id = ?', (student_id,))
            user = cursor.fetchone()
            if not user:
                print(f"User with Student ID '{student_id}' not found.")
                return

            print(f"\n--- Modifying User: {user['name']} (ID: {user['student_id']}) ---")
            print(f"Current Name: {user['name']}")
            print(f"Current RFID UID: {user['rfid_uid_hex'] if user['rfid_uid_hex'] else 'N/A'}")
            print(f"Current Face Label: {user['face_label'] if user['face_label'] is not None else 'N/A'}")

            new_name = input(f"Enter new name (leave blank to keep '{user['name']}'): ").strip()
            new_rfid_uid = input(f"Enter new RFID UID (leave blank to keep '{user['rfid_uid_hex'] if user['rfid_uid_hex'] else 'N/A'}', or type 'NONE' to clear): ").strip().upper()
            new_face_label_str = input(f"Enter new Face Label (leave blank to keep '{user['face_label'] if user['face_label'] is not None else 'N/A'}', or type 'NONE' to clear): ").strip()

            update_fields = {}
            if new_name:
                update_fields['name'] = new_name
            
            if new_rfid_uid:
                if new_rfid_uid == 'NONE':
                    update_fields['rfid_uid_hex'] = None
                else:
                    # Check for duplicate RFID UID before updating
                    cursor.execute('SELECT student_id FROM users WHERE rfid_uid_hex = ? AND student_id != ?', (new_rfid_uid, student_id))
                    if cursor.fetchone():
                        print(f"Error: RFID UID '{new_rfid_uid}' is already assigned to another user. Update cancelled.")
                        return
                    update_fields['rfid_uid_hex'] = new_rfid_uid
            
            if new_face_label_str:
                if new_face_label_str.upper() == 'NONE':
                    update_fields['face_label'] = None
                else:
                    try:
                        new_face_label = int(new_face_label_str)
                        # Check for duplicate face label
                        cursor.execute('SELECT student_id FROM users WHERE face_label = ? AND student_id != ?', (new_face_label, student_id))
                        if cursor.fetchone():
                            print(f"Error: Face Label '{new_face_label}' is already assigned to another user. Update cancelled.")
                            return
                        update_fields['face_label'] = new_face_label
                    except ValueError:
                        print("Invalid input for Face Label. Must be an integer or 'NONE'. Update cancelled.")
                        return

            if not update_fields:
                print("No changes specified. User modification cancelled.")
                return

            set_clauses = [f"{key} = ?" for key in update_fields.keys()]
            query = f"UPDATE users SET {', '.join(set_clauses)} WHERE student_id = ?"
            values = list(update_fields.values()) + [student_id]

            cursor.execute(query, values)
            conn.commit()
            print(f"User '{student_id}' updated successfully.")

        except sqlite3.Error as e:
            print(f"Database error during user modification: {e}")
        except Exception as e:
            print(f"An unexpected error occurred during user modification: {e}")
        finally:
            conn.close()

    def delete_user(self):
        """Deletes a specific user by Student ID."""
        self.view_all_users()
        student_id_to_delete = input("\nEnter Student ID of the user to delete: ").strip().upper()
        if not student_id_to_delete:
            print("Student ID cannot be empty. Deletion cancelled.")
            return

        conn = self._get_db_connection()
        if not conn: return
        cursor = conn.cursor()
        
        try:
            cursor.execute('SELECT name FROM users WHERE student_id = ?', (student_id_to_delete,))
            user_data = cursor.fetchone()

            if not user_data:
                print(f"User with Student ID '{student_id_to_delete}' not found.")
                return
            
            user_name = user_data['name']
            
            confirm = input(f"Are you sure you want to delete user '{user_name}' (ID: '{student_id_to_delete}')? This will also delete all their attendance records. (y/n): ").lower()
            if confirm != 'y':
                print("User deletion cancelled.")
                return

            cursor.execute('DELETE FROM users WHERE student_id = ?', (student_id_to_delete,))
            conn.commit()
            print(f"User '{user_name}' and their attendance records deleted successfully.")

        except sqlite3.Error as e:
            print(f"Database error during user deletion: {e}")
        except Exception as e:
            print(f"An unexpected error occurred during user deletion: {e}")
        finally:
            conn.close()

    def delete_all_users(self):
        """Deletes all users from the database."""
        confirm = input("Are you absolutely sure you want to delete ALL users? This action is irreversible and will delete ALL associated attendance records. (y/n): ").lower()
        if confirm != 'y':
            print("Deletion of all users cancelled.")
            return

        conn = self._get_db_connection()
        if not conn: return
        cursor = conn.cursor()
        try:
            cursor.execute('DELETE FROM users')
            conn.commit()
            print("All user records and associated attendance records deleted successfully.")
        except sqlite3.Error as e:
            print(f"Database error deleting all users: {e}")
        finally:
            conn.close()

    def delete_attendance_records(self):
        """Allows deletion of all or specific attendance records."""
        print("\n--- Delete Attendance Records ---")
        print("1. Delete ALL attendance records")
        print("2. Delete specific attendance records (by Student ID or Date)")
        print("3. Cancel")

        choice = input("Enter your choice: ").strip()

        if choice == '1':
            confirm = input("Are you absolutely sure you want to delete ALL attendance records? This action is irreversible. (y/n): ").lower()
            if confirm == 'y':
                conn = self._get_db_connection()
                if not conn: return
                cursor = conn.cursor()
                try:
                    cursor.execute('DELETE FROM attendance')
                    conn.commit()
                    print("✓ All attendance records deleted successfully.")
                except sqlite3.Error as e:
                    print(f"Error deleting all attendance records: {e}")
                finally:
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

        conn = self._get_db_connection()
        if not conn: return
        cursor = conn.cursor()
        
        try:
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
            conn.close()

    def main_menu(self):
        """Displays the main menu for the database manager and handles user choices."""
        while True:
            print("\n--- Attendance Database Manager Menu ---")
            print("1. View All Registered Users")
            print("2. View All Attendance Records")
            print("3. Modify User Details (Name, RFID, Face Label)")
            print("4. Delete Specific User")
            print("5. Delete All Users")
            print("6. Delete Attendance Records")
            print("7. Exit")
            
            choice = input("Enter your choice: ").strip()
            
            if choice == '1':
                self.view_all_users()
            elif choice == '2':
                self.view_all_attendance_records()
            elif choice == '3':
                self.modify_user_details()
            elif choice == '4':
                self.delete_user()
            elif choice == '5':
                self.delete_all_users()
            elif choice == '6':
                self.delete_attendance_records()
            elif choice == '7':
                print("Exiting Attendance Database Manager. Goodbye!")
                break
            else:
                print("Invalid choice. Please try again.")

if __name__ == "__main__":
    manager = AttendanceDBManager()
    manager.main_menu()
