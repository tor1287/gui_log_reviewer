import sys
import socket
import time
import csv
from pathlib import Path
from PySide6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
    QPushButton, QLabel, QSlider, QFileDialog, QSpinBox, QGroupBox,
    QLineEdit, QMessageBox, QProgressBar
)
from PySide6.QtCore import QThread, Signal, Qt, QTimer
from PySide6.QtGui import QIcon


class ReplayWorker(QThread):
    """Worker thread for replaying telemetry data"""
    
    # Signals
    progress_updated = Signal(int, int)  # current_row, total_rows
    status_updated = Signal(str)
    telemetry_updated = Signal(dict)  # Current telemetry data
    finished = Signal()
    error_occurred = Signal(str)
    
    def __init__(self, csv_file, host, port, update_rate):
        super().__init__()
        self.csv_file = csv_file
        self.host = host
        self.port = port
        self.update_rate = update_rate
        
        self.is_paused = False
        self.is_running = True
        self.current_position = 0
        self.jump_to_position = None
        self.telemetry_data = []
        self.sock = None
        
    def load_telemetry_data(self):
        """Load all telemetry data from CSV file"""
        try:
            with open(self.csv_file, 'r') as f:
                reader = csv.DictReader(f)
                self.telemetry_data = list(reader)
            return True
        except Exception as e:
            self.error_occurred.emit(f"Error loading file: {str(e)}")
            return False
    
    def create_udp_packet(self, alt, lat, lon, roll, pitch, heading):
        """Create UDP packet for FlightGear inject-v1 protocol"""
        packet = f"{alt:.1f},{lat:.7f},{lon:.7f},{roll:.1f},{pitch:.1f},{heading:.1f}\n"
        return packet.encode('utf-8')
    
    def send_telemetry(self, row_data):
        """Send a single telemetry packet"""
        try:
            alt = float(row_data['Altitude_ft'])
            lat = float(row_data['Latitude_deg'])
            lon = float(row_data['Longitude_deg'])
            roll = float(row_data['Roll_deg'])
            pitch = float(row_data['Pitch_deg'])
            heading = float(row_data['Heading_deg'])
            
            packet = self.create_udp_packet(alt, lat, lon, roll, pitch, heading)
            self.sock.sendto(packet, (self.host, self.port))
            
            # Emit telemetry data for display
            telemetry = {
                'altitude': alt,
                'latitude': lat,
                'longitude': lon,
                'roll': roll,
                'pitch': pitch,
                'heading': heading
            }
            self.telemetry_updated.emit(telemetry)
            
        except Exception as e:
            self.error_occurred.emit(f"Error sending data: {str(e)}")
    
    def run(self):
        """Main replay loop"""
        # Load telemetry data
        if not self.load_telemetry_data():
            return
        
        if len(self.telemetry_data) == 0:
            self.error_occurred.emit("No data in CSV file")
            return
        
        # Create UDP socket
        try:
            self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        except Exception as e:
            self.error_occurred.emit(f"Socket error: {str(e)}")
            return
        
        self.status_updated.emit(f"Replaying {len(self.telemetry_data)} positions")
        
        delay = 1.0 / self.update_rate
        total_rows = len(self.telemetry_data)
        
        try:
            while self.is_running and self.current_position < total_rows:
                # Handle jump requests
                if self.jump_to_position is not None:
                    self.current_position = self.jump_to_position
                    self.jump_to_position = None
                    if self.current_position >= total_rows:
                        self.current_position = total_rows - 1
                    elif self.current_position < 0:
                        self.current_position = 0
                
                # Handle pause
                if self.is_paused:
                    # Keep sending current position while paused
                    if 0 <= self.current_position < total_rows:
                        self.send_telemetry(self.telemetry_data[self.current_position])
                    time.sleep(delay)
                    continue
                
                # Send current telemetry
                row_data = self.telemetry_data[self.current_position]
                self.send_telemetry(row_data)
                
                # Update progress
                self.progress_updated.emit(self.current_position + 1, total_rows)
                
                self.current_position += 1
                time.sleep(delay)
            
            # Replay completed
            if self.is_running:
                self.status_updated.emit("Replay completed - Holding last position")
                # Keep sending last position
                while self.is_running:
                    if self.telemetry_data:
                        self.send_telemetry(self.telemetry_data[-1])
                    time.sleep(delay)
            
        except Exception as e:
            self.error_occurred.emit(f"Runtime error: {str(e)}")
        finally:
            if self.sock:
                self.sock.close()
            self.finished.emit()
    
    def pause(self):
        """Pause the replay"""
        self.is_paused = True
    
    def resume(self):
        """Resume the replay"""
        self.is_paused = False
    
    def stop(self):
        """Stop the replay"""
        self.is_running = False
    
    def jump_to(self, position):
        """Jump to a specific position in the replay"""
        self.jump_to_position = position
    
    def skip_forward(self, seconds):
        """Skip forward by specified seconds"""
        skip_rows = int(seconds * self.update_rate)
        self.jump_to_position = min(
            self.current_position + skip_rows,
            len(self.telemetry_data) - 1
        )
    
    def skip_backward(self, seconds):
        """Skip backward by specified seconds"""
        skip_rows = int(seconds * self.update_rate)
        self.jump_to_position = max(self.current_position - skip_rows, 0)


class FlightGearReplayGUI(QMainWindow):
    def __init__(self):
        super().__init__()
        self.worker = None
        self.csv_file = 'flightgear_telemetry.txt'
        self.init_ui()
        
    def init_ui(self):
        self.setWindowTitle('FlightGear Log Replay')
        self.setGeometry(100, 100, 800, 600)
        
        # Central widget
        central_widget = QWidget()
        self.setCentralWidget(central_widget)
        main_layout = QVBoxLayout(central_widget)
        
        # Title
        title = QLabel('FlightGear Log Replay Tool')
        title.setStyleSheet('font-size: 18px; font-weight: bold; padding: 10px;')
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        main_layout.addWidget(title)
        
        # Configuration Group
        config_group = QGroupBox('Configuration')
        config_layout = QVBoxLayout()
        
        # File selection
        file_layout = QHBoxLayout()
        file_layout.addWidget(QLabel('Log File:'))
        self.file_path_edit = QLineEdit(self.csv_file)
        file_layout.addWidget(self.file_path_edit)
        browse_btn = QPushButton('Browse...')
        browse_btn.clicked.connect(self.browse_file)
        file_layout.addWidget(browse_btn)
        config_layout.addLayout(file_layout)
        
        # Host and Port
        network_layout = QHBoxLayout()
        network_layout.addWidget(QLabel('FlightGear Host:'))
        self.host_edit = QLineEdit('127.0.0.1')
        network_layout.addWidget(self.host_edit)
        network_layout.addWidget(QLabel('Port:'))
        self.port_spinbox = QSpinBox()
        self.port_spinbox.setRange(1, 65535)
        self.port_spinbox.setValue(5501)
        network_layout.addWidget(self.port_spinbox)
        config_layout.addLayout(network_layout)
        
        # Update rate
        rate_layout = QHBoxLayout()
        rate_layout.addWidget(QLabel('Update Rate (Hz):'))
        self.rate_spinbox = QSpinBox()
        self.rate_spinbox.setRange(1, 100)
        self.rate_spinbox.setValue(10)
        rate_layout.addWidget(self.rate_spinbox)
        rate_layout.addStretch()
        config_layout.addLayout(rate_layout)
        
        config_group.setLayout(config_layout)
        main_layout.addWidget(config_group)
        
        # Telemetry Display Group
        telemetry_group = QGroupBox('Current Telemetry')
        telemetry_layout = QVBoxLayout()
        
        # Position data
        position_layout = QHBoxLayout()
        self.alt_label = QLabel('Altitude: --- ft')
        self.lat_label = QLabel('Latitude: --- °')
        self.lon_label = QLabel('Longitude: --- °')
        position_layout.addWidget(self.alt_label)
        position_layout.addWidget(self.lat_label)
        position_layout.addWidget(self.lon_label)
        telemetry_layout.addLayout(position_layout)
        
        # Attitude data
        attitude_layout = QHBoxLayout()
        self.roll_label = QLabel('Roll: --- °')
        self.pitch_label = QLabel('Pitch: --- °')
        self.heading_label = QLabel('Heading: --- °')
        attitude_layout.addWidget(self.roll_label)
        attitude_layout.addWidget(self.pitch_label)
        attitude_layout.addWidget(self.heading_label)
        telemetry_layout.addLayout(attitude_layout)
        
        telemetry_group.setLayout(telemetry_layout)
        main_layout.addWidget(telemetry_group)
        
        # Progress Group
        progress_group = QGroupBox('Replay Progress')
        progress_layout = QVBoxLayout()
        
        # Progress bar
        self.progress_bar = QProgressBar()
        self.progress_bar.setValue(0)
        progress_layout.addWidget(self.progress_bar)
        
        # Position slider
        slider_layout = QHBoxLayout()
        slider_layout.addWidget(QLabel('Position:'))
        self.position_slider = QSlider(Qt.Orientation.Horizontal)
        self.position_slider.setRange(0, 100)
        self.position_slider.setValue(0)
        self.position_slider.valueChanged.connect(self.slider_changed)
        slider_layout.addWidget(self.position_slider)
        self.position_label = QLabel('0 / 0')
        slider_layout.addWidget(self.position_label)
        progress_layout.addLayout(slider_layout)
        
        progress_group.setLayout(progress_layout)
        main_layout.addWidget(progress_group)
        
        # Controls Group
        controls_group = QGroupBox('Playback Controls')
        controls_layout = QVBoxLayout()
        
        # Main control buttons
        main_controls = QHBoxLayout()
        self.start_btn = QPushButton('▶ Start')
        self.start_btn.clicked.connect(self.start_replay)
        self.start_btn.setStyleSheet('font-size: 14px; padding: 8px;')
        
        self.pause_btn = QPushButton('⏸ Pause')
        self.pause_btn.clicked.connect(self.pause_replay)
        self.pause_btn.setEnabled(False)
        self.pause_btn.setStyleSheet('font-size: 14px; padding: 8px;')
        
        self.resume_btn = QPushButton('▶ Resume')
        self.resume_btn.clicked.connect(self.resume_replay)
        self.resume_btn.setEnabled(False)
        self.resume_btn.setStyleSheet('font-size: 14px; padding: 8px;')
        
        self.stop_btn = QPushButton('⏹ Stop')
        self.stop_btn.clicked.connect(self.stop_replay)
        self.stop_btn.setEnabled(False)
        self.stop_btn.setStyleSheet('font-size: 14px; padding: 8px;')
        
        main_controls.addWidget(self.start_btn)
        main_controls.addWidget(self.pause_btn)
        main_controls.addWidget(self.resume_btn)
        main_controls.addWidget(self.stop_btn)
        controls_layout.addLayout(main_controls)
        
        # Skip controls
        skip_controls = QHBoxLayout()
        self.skip_back_30_btn = QPushButton('⏪ -30s')
        self.skip_back_30_btn.clicked.connect(lambda: self.skip_backward(30))
        self.skip_back_30_btn.setEnabled(False)
        
        self.skip_back_10_btn = QPushButton('⏪ -10s')
        self.skip_back_10_btn.clicked.connect(lambda: self.skip_backward(10))
        self.skip_back_10_btn.setEnabled(False)
        
        self.skip_forward_10_btn = QPushButton('⏩ +10s')
        self.skip_forward_10_btn.clicked.connect(lambda: self.skip_forward(10))
        self.skip_forward_10_btn.setEnabled(False)
        
        self.skip_forward_30_btn = QPushButton('⏩ +30s')
        self.skip_forward_30_btn.clicked.connect(lambda: self.skip_forward(30))
        self.skip_forward_30_btn.setEnabled(False)
        
        skip_controls.addWidget(self.skip_back_30_btn)
        skip_controls.addWidget(self.skip_back_10_btn)
        skip_controls.addWidget(self.skip_forward_10_btn)
        skip_controls.addWidget(self.skip_forward_30_btn)
        controls_layout.addLayout(skip_controls)
        
        controls_group.setLayout(controls_layout)
        main_layout.addWidget(controls_group)
        
        # Status bar
        self.status_label = QLabel('Ready')
        self.status_label.setStyleSheet('padding: 10px; background-color: #f0f0f0; border-radius: 5px;')
        main_layout.addWidget(self.status_label)
        
        # Track if slider is being dragged
        self.slider_being_dragged = False
        self.position_slider.sliderPressed.connect(self.slider_pressed)
        self.position_slider.sliderReleased.connect(self.slider_released)
        
    def browse_file(self):
        """Open file dialog to select CSV file"""
        file_path, _ = QFileDialog.getOpenFileName(
            self,
            'Select Telemetry Log File',
            '',
            'Text Files (*.txt);;CSV Files (*.csv);;All Files (*)'
        )
        if file_path:
            self.file_path_edit.setText(file_path)
            self.csv_file = file_path
    
    def start_replay(self):
        """Start the replay"""
        csv_file = self.file_path_edit.text()
        
        # Validate file exists
        if not Path(csv_file).exists():
            QMessageBox.warning(self, 'File Not Found', f'Cannot find file: {csv_file}')
            return
        
        # Get configuration
        host = self.host_edit.text()
        port = self.port_spinbox.value()
        update_rate = self.rate_spinbox.value()
        
        # Create and configure worker
        self.worker = ReplayWorker(csv_file, host, port, update_rate)
        self.worker.progress_updated.connect(self.update_progress)
        self.worker.status_updated.connect(self.update_status)
        self.worker.telemetry_updated.connect(self.update_telemetry)
        self.worker.finished.connect(self.replay_finished)
        self.worker.error_occurred.connect(self.show_error)
        
        # Update UI
        self.start_btn.setEnabled(False)
        self.pause_btn.setEnabled(True)
        self.stop_btn.setEnabled(True)
        self.skip_back_30_btn.setEnabled(True)
        self.skip_back_10_btn.setEnabled(True)
        self.skip_forward_10_btn.setEnabled(True)
        self.skip_forward_30_btn.setEnabled(True)
        
        # Disable configuration during replay
        self.file_path_edit.setEnabled(False)
        self.host_edit.setEnabled(False)
        self.port_spinbox.setEnabled(False)
        self.rate_spinbox.setEnabled(False)
        
        # Start worker thread
        self.worker.start()
        self.status_label.setText('Replay started...')
    
    def pause_replay(self):
        """Pause the replay"""
        if self.worker:
            self.worker.pause()
            self.pause_btn.setEnabled(False)
            self.resume_btn.setEnabled(True)
            self.status_label.setText('Paused')
    
    def resume_replay(self):
        """Resume the replay"""
        if self.worker:
            self.worker.resume()
            self.pause_btn.setEnabled(True)
            self.resume_btn.setEnabled(False)
            self.status_label.setText('Replaying...')
    
    def stop_replay(self):
        """Stop the replay"""
        if self.worker:
            self.worker.stop()
            self.status_label.setText('Stopping...')
    
    def skip_forward(self, seconds):
        """Skip forward by specified seconds"""
        if self.worker:
            self.worker.skip_forward(seconds)
            self.status_label.setText(f'Skipped forward {seconds}s')
    
    def skip_backward(self, seconds):
        """Skip backward by specified seconds"""
        if self.worker:
            self.worker.skip_backward(seconds)
            self.status_label.setText(f'Skipped backward {seconds}s')
    
    def slider_pressed(self):
        """Handle slider press"""
        self.slider_being_dragged = True
    
    def slider_released(self):
        """Handle slider release"""
        self.slider_being_dragged = False
        if self.worker and self.worker.telemetry_data:
            # Jump to the selected position
            total_rows = len(self.worker.telemetry_data)
            position = int((self.position_slider.value() / 100.0) * total_rows)
            self.worker.jump_to(position)
            self.status_label.setText(f'Jumped to position {position}')
    
    def slider_changed(self, value):
        """Handle slider value change"""
        if self.worker and self.worker.telemetry_data and not self.slider_being_dragged:
            total_rows = len(self.worker.telemetry_data)
            position = int((value / 100.0) * total_rows)
            self.position_label.setText(f'{position} / {total_rows}')
    
    def update_progress(self, current, total):
        """Update progress bar"""
        if not self.slider_being_dragged:
            progress_percent = int((current / total) * 100)
            self.progress_bar.setValue(progress_percent)
            self.position_slider.setValue(progress_percent)
            self.position_label.setText(f'{current} / {total}')
    
    def update_status(self, status):
        """Update status label"""
        self.status_label.setText(status)
    
    def update_telemetry(self, telemetry):
        """Update telemetry display"""
        self.alt_label.setText(f'Altitude: {telemetry["altitude"]:.1f} ft')
        self.lat_label.setText(f'Latitude: {telemetry["latitude"]:.7f} °')
        self.lon_label.setText(f'Longitude: {telemetry["longitude"]:.7f} °')
        self.roll_label.setText(f'Roll: {telemetry["roll"]:.1f} °')
        self.pitch_label.setText(f'Pitch: {telemetry["pitch"]:.1f} °')
        self.heading_label.setText(f'Heading: {telemetry["heading"]:.1f} °')
    
    def replay_finished(self):
        """Handle replay completion"""
        self.start_btn.setEnabled(True)
        self.pause_btn.setEnabled(False)
        self.resume_btn.setEnabled(False)
        self.stop_btn.setEnabled(False)
        self.skip_back_30_btn.setEnabled(False)
        self.skip_back_10_btn.setEnabled(False)
        self.skip_forward_10_btn.setEnabled(False)
        self.skip_forward_30_btn.setEnabled(False)
        
        # Re-enable configuration
        self.file_path_edit.setEnabled(True)
        self.host_edit.setEnabled(True)
        self.port_spinbox.setEnabled(True)
        self.rate_spinbox.setEnabled(True)
        
        self.status_label.setText('Replay finished')
    
    def show_error(self, error_msg):
        """Show error message"""
        QMessageBox.critical(self, 'Error', error_msg)
        self.status_label.setText(f'Error: {error_msg}')
    
    def closeEvent(self, event):
        """Handle window close event"""
        if self.worker and self.worker.isRunning():
            reply = QMessageBox.question(
                self,
                'Confirm Exit',
                'Replay is running. Are you sure you want to exit?',
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No
            )
            
            if reply == QMessageBox.StandardButton.Yes:
                self.worker.stop()
                self.worker.wait()
                event.accept()
            else:
                event.ignore()
        else:
            event.accept()


def main():
    app = QApplication(sys.argv)
    
    # Set application style
    app.setStyle('Fusion')
    
    window = FlightGearReplayGUI()
    window.show()
    
    sys.exit(app.exec())


if __name__ == '__main__':
    main()