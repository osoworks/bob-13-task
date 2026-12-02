# recovery_table.py

from PySide6.QtWidgets import QWidget, QVBoxLayout, QTableView, QLabel, QHeaderView
from PySide6.QtCore import Qt, QThread, Signal
from database import SQLiteTableModel, load_recovery_data_from_db
from no_focus_frame_style import NoFocusFrameStyle
import subprocess
import sys
import os
import sqlite3
import shutil
from datetime import datetime

class RecoveryThread(QThread):
    """백그라운드에서 복구 스크립트를 실행하는 스레드."""
    recovery_info = Signal(str)   # 정보 메시지 전달
    recovery_error = Signal(str)  # 오류 메시지 전달

    def __init__(self, parse_recovery_path, parse_process_path, original_db, recovered_db):
        super().__init__()
        self.parse_recovery_path = parse_recovery_path
        self.parse_process_path = parse_process_path
        self.original_db = original_db
        self.recovered_db = recovered_db

    def run(self):
        try:
            # parse_recovery.py 실행
            cmd_recovery = [sys.executable, self.parse_recovery_path, self.original_db, self.recovered_db]
            result_recovery = subprocess.run(cmd_recovery, capture_output=True, text=True)
            recovery_output = result_recovery.stdout + "\n" + result_recovery.stderr
            if result_recovery.returncode != 0:
                self.recovery_error.emit(f"parse_recovery.py 오류: {result_recovery.stderr}")
                return

            # parse_process.py 실행
            cmd_process = [sys.executable, self.parse_process_path, self.recovered_db]
            result_process = subprocess.run(cmd_process, capture_output=True, text=True)
            process_output = result_process.stdout + "\n" + result_process.stderr
            if result_process.returncode != 0:
                self.recovery_error.emit(f"parse_process.py 오류: {result_process.stderr}")
                return

            # 모든 출력 메시지를 결합하여 전달
            combined_output = recovery_output + "\n" + process_output
            self.recovery_info.emit("복구 스크립트가 성공적으로 실행되었습니다.")
        except sqlite3.Error as e:
            self.recovery_error.emit(f"원본 데이터베이스 접근 중 오류 발생: {e}")
        except Exception as e:
            self.recovery_error.emit(f"복구 스크립트 실행 중 예외 발생: {e}")

class RecoveryTableWidget(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.original_db_path = ""
        self.recovered_db_path = ""
        self.thread = None
        self.setup_ui()
        
        # 기존의 self 시그널 연결 제거
        # self.recovery_info.connect(self.on_recovery_info)
        # self.recovery_error.connect(self.on_recovery_error)

    def setup_ui(self):
        layout = QVBoxLayout(self)

        # 상태 레이블 추가
        self.status_label = QLabel("")
        self.status_label.setAlignment(Qt.AlignCenter)
        layout.addWidget(self.status_label)

        # QTableView 설정
        self.table_view = QTableView()
        self.table_view.setStyle(NoFocusFrameStyle())
        self.table_view.setSortingEnabled(True)
        
        # 테이블 크기 정책 설정
        header = self.table_view.horizontalHeader()
        header.setStretchLastSection(False)
        
        layout.addWidget(self.table_view)

        # 정보 메시지 레이블 추가
        self.info_label = QLabel("")
        self.info_label.setAlignment(Qt.AlignCenter)
        self.info_label.setStyleSheet("color: green; font-weight: bold;")
        layout.addWidget(self.info_label)
        self.info_label.hide()

        # 오류 메시지 레이블 추가
        self.error_label = QLabel("데이터를 불러올 수 없습니다.")
        self.error_label.setAlignment(Qt.AlignCenter)
        self.error_label.setStyleSheet("color: red; font-weight: bold;")
        layout.addWidget(self.error_label)
        self.error_label.hide()

    def set_db_paths(self, original_db_path, recovered_db_path):
        try:
            print(f"\nRecovery 프로세스 시작: {recovered_db_path}")
            '''
            1. WindowCapture 테이블 확인
                - 데이터베이스의 WindowCapture 테이블을 검사
                - 삭제된 레코드가 있는지 확인
                - 복구가 필요한지 판단
            '''
            print("\n[1단계] WindowCapture 테이블 확인")
            print(f"확인할 DB 파일 경로: {recovered_db_path}")
            conn = sqlite3.connect(recovered_db_path)
            cursor = conn.cursor()

            # 테이블 존재 여부 확인
            cursor.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='WindowCapture'")
            if cursor.fetchone() is None:
                print(f"현재 DB에 존재하는 테이블 목록:")
                cursor.execute("SELECT name FROM sqlite_master WHERE type='table'")
                tables = cursor.fetchall()
                for table in tables:
                    print(f"- {table[0]}")

            # 참고용 로그만 남긴다. 살아 있는 WindowCapture가 0건이어도(스냅샷 전체 삭제)
            # DB 페이지·WAL에 삭제 레코드가 남아 있을 수 있으므로 복구는 계속 진행한다.
            # (이전에는 MIN(Id)가 NULL이면 여기서 복구를 중단했다)
            try:
                cursor.execute("SELECT MIN(Id), MAX(Id), COUNT(*) FROM WindowCapture;")
                min_id, max_id, live_rows = cursor.fetchone()
                cursor.execute("SELECT NextId FROM IdTable;")
                id_table_row = cursor.fetchone()
                print(f"살아 있는 WindowCapture {live_rows}건 (Id {min_id}~{max_id}), "
                      f"IdTable.NextId {id_table_row[0] if id_table_row else None}")
                if not live_rows:
                    print("살아 있는 WindowCapture가 없습니다. 삭제 레코드 복구를 계속 진행합니다.")
            except sqlite3.Error as e:
                print(f"WindowCapture/IdTable 조회 실패 (복구는 계속 진행): {e}")

            conn.close()
            '''
            2. 복구 준비 작업
                - Recover_Output 디렉토리 설정
                - 기존 파일 정리
                - 복구 준비 작업 수행
            '''
            print("\n[2단계] 복구 준비 작업")
            
            # Recover_Output 디렉토리 설정
            recover_output_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "Recover_Output")
            if not os.path.exists(recover_output_dir):
                os.makedirs(recover_output_dir)
            
            # 기존 파일들의 연결을 닫고 삭제
            self.table_view.setModel(None)  # 테이블 모델 연결 해제
            if hasattr(self, 'conn') and self.conn:
                self.conn.close()
            
            # recovered_with_sqlite_recovery.db 파일이 존재하면 삭제
            self.recovered_db_path = os.path.join(recover_output_dir, "recovered_with_sqlite_recovery.db")
            if os.path.exists(self.recovered_db_path):
                try:
                    os.remove(self.recovered_db_path)
                    print(f"기존 recovered_with_sqlite_recovery.db 파일을 삭제했습니다.")
                except Exception as e:
                    print(f"파일 삭제 중 오류 발생: {e}")
                
            # remained.db-wal 파일 경로 설정
            remained_wal = os.path.join(recover_output_dir, "remained.db-wal")
            
            # Recover_Output 디렉토리에서 remained.db-wal 파일 확인
            if not os.path.exists(remained_wal):
                print(f"WAL 파일을 찾을 수 없습니다: {remained_wal}")
            else:
                print(f"WAL 파일을 찾았습니다: {remained_wal}")
            
            # 경로 설정
            self.original_db_path = os.path.join(recover_output_dir, "recovered_with_wal.db")
            self.recovered_db_path = os.path.join(recover_output_dir, "recovered_with_sqlite_recovery.db")
            
            # 원본 DB 파일을 recovered_with_wal.db로 복사
            shutil.copy2(original_db_path, self.original_db_path)
            print(f"원본 DB를 복사했습니다: {self.original_db_path}")
            
            '''
            3. WAL 복구 실행 전 DB 연결 닫기
                - parse_recover.py 수행
                - 실제 SQLite 복구 작업 수행
                - 삭제된 레코드 복구 (lost and found 테이블 생성됨)
            '''
            print("\n[3단계] SQLite Recovery 실행")
            if hasattr(self, 'conn') and self.conn:
                self.conn.close()
                print("기존 DB 연결을 닫았습니다.")
            
            current_dir = os.path.dirname(os.path.abspath(__file__))
            recovery_path = os.path.join(current_dir, "parse_recovery.py")
            legacy_error = None  # .recover 단계가 실패해도 카빙 결과는 표시한다
            try:
                result = subprocess.run(
                    [sys.executable, recovery_path, self.original_db_path, self.recovered_db_path],
                    capture_output=True,
                    text=True,
                    check=True
                )
                print(result.stdout)
            except subprocess.CalledProcessError as e:
                print(f"parse_recovery.py 실행 중 오류:\n출력: {e.stdout}\n오류: {e.stderr}")
                legacy_error = "sqlite3 .recover 단계 실패 (출력 로그 참조)"

            '''
            4. Process 실행
                - parse_process.py 수행
                - re_WindowCapture 테이블 생성
                - 생성된 lost and found 테이블에서 windowcapture 레코드를 추출하여 re_windowcapture 테이블에 저장
            '''
            print("\n[4단계] Process 실행")
            process_path = os.path.join(current_dir, "parse_process.py")
            if legacy_error is None:
                try:
                    result = subprocess.run(
                        [sys.executable, process_path, self.recovered_db_path],
                        capture_output=True,
                        text=True,
                        check=True
                    )
                    print(result.stdout)
                except subprocess.CalledProcessError as e:
                    print(f"parse_process.py 실행 중 오류:\n출력: {e.stdout}\n오류: {e.stderr}")
                    legacy_error = "lost_and_found 처리 단계 실패 (출력 로그 참조)"

            '''
            5. WAL 복구 실행
                - recovery-wal-app-gui.py 수행
                - WAL 파일에서 데이터 복구
            '''
            print("\n[5단계] WAL 복구 실행")
            if hasattr(self, 'conn') and self.conn:
                self.conn.close()
                print("기존 DB 연결을 닫았습니다.")
            
            recovery_wal_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "recovery-wal-app-gui.py")
            legacy_wal_error = None
            try:
                result = subprocess.run(
                    [sys.executable, recovery_wal_path, self.original_db_path],
                    check=True, capture_output=True, text=True
                )
                print(result.stdout)
            except subprocess.CalledProcessError as e:
                print(f"recovery-wal-app-gui.py 실행 중 오류:\n출력: {e.stdout}\n오류: {e.stderr}")
                legacy_wal_error = "기존 WAL 페이지 단계 실패 (출력 로그 참조)"

            ''' 
            6. WAL DB에서 테이블 복사
                - 복구된 데이터베이스에서 테이블 복사
                - re_App, re_Web, re_WindowCaptureAppRelation, re_WindowCaptureWebRelation 테이블 복사
            '''
            print("\n[6단계] WAL DB에서 테이블 복사")
            wal_path = os.path.join(recover_output_dir, "recovered_with_wal.db")
            if not os.path.exists(wal_path) and legacy_wal_error is None:
                legacy_wal_error = "기존 WAL 페이지 단계 결과 없음"
            if os.path.exists(wal_path):
              try:
                wal_conn = sqlite3.connect(wal_path)
                recovery_conn = sqlite3.connect(self.recovered_db_path)
                
                cursor_wal = wal_conn.cursor()
                cursor_recovery = recovery_conn.cursor()
                
                try:
                    # App 테이블 복사
                    cursor_recovery.execute("DROP TABLE IF EXISTS re_App")
                    cursor_recovery.execute("""
                        CREATE TABLE re_App (
                            Id INTEGER PRIMARY KEY,
                            WindowsAppId TEXT,
                            IconUri TEXT,
                            Name TEXT,
                            Path TEXT,
                            Properties TEXT
                        )
                    """)
                    
                    cursor_wal.execute("SELECT Id, WindowsAppId, IconUri, Name, Path, Properties FROM App")
                    app_data = cursor_wal.fetchall()
                    cursor_recovery.executemany("INSERT INTO re_App VALUES (?, ?, ?, ?, ?, ?)", app_data)
                    print(f"\nApp 테이블 복사 완료: {len(app_data)}개 레코드")
                    
                    # Web 테이블 복사
                    cursor_recovery.execute("DROP TABLE IF EXISTS re_Web")
                    cursor_recovery.execute("""
                        CREATE TABLE re_Web (
                            Id INTEGER PRIMARY KEY,
                            Domain TEXT,
                            Uri TEXT,
                            IconUri TEXT,
                            Properties TEXT
                        )
                    """)
                    
                    cursor_wal.execute("SELECT Id, Domain, Uri, IconUri, Properties FROM Web")
                    web_data = cursor_wal.fetchall()
                    cursor_recovery.executemany("INSERT INTO re_Web VALUES (?, ?, ?, ?, ?)", web_data)
                    print(f"Web 테이블 복사 완료: {len(web_data)}개 레코드")
                    
                    # WindowCaptureAppRelation 테이블 복사
                    cursor_recovery.execute("DROP TABLE IF EXISTS re_WindowCaptureAppRelation")
                    cursor_recovery.execute("""
                        CREATE TABLE re_WindowCaptureAppRelation (
                            WindowCaptureId INTEGER,
                            AppId INTEGER,
                            PRIMARY KEY (WindowCaptureId, AppId)
                        )
                    """)
                    
                    cursor_wal.execute("SELECT WindowCaptureId, AppId FROM WindowCaptureAppRelation")
                    relation_data = cursor_wal.fetchall()
                    cursor_recovery.executemany("INSERT INTO re_WindowCaptureAppRelation VALUES (?, ?)", relation_data)
                    print(f"WindowCaptureAppRelation 테이블 복사 완료: {len(relation_data)}개 레코드")
                    
                    # WindowCaptureWebRelation 테이블 복사
                    cursor_recovery.execute("DROP TABLE IF EXISTS re_WindowCaptureWebRelation")
                    cursor_recovery.execute("""
                        CREATE TABLE re_WindowCaptureWebRelation (
                            WindowCaptureId INTEGER,
                            WebId INTEGER,
                            PRIMARY KEY (WindowCaptureId, WebId)
                        )
                    """)
                    
                    cursor_wal.execute("SELECT WindowCaptureId, WebId FROM WindowCaptureWebRelation")
                    web_relation_data = cursor_wal.fetchall()
                    cursor_recovery.executemany("INSERT INTO re_WindowCaptureWebRelation VALUES (?, ?)", web_relation_data)
                    print(f"WindowCaptureWebRelation 테이블 복사 완료: {len(web_relation_data)}개 레코드")
                    
                    recovery_conn.commit()
                    print("테이블 복사 작업이 완료되었습니다.")
                finally:
                    wal_conn.close()
                    recovery_conn.close()
              except sqlite3.Error as e:
                print(f"기존 WAL 테이블 복사 실패: {e}")
                legacy_wal_error = f"기존 WAL 테이블 복사 실패: {e}"

            '''
            7. 복구 완료 메시지 표시
                - 복구 결과 확인
                - 결과 메시지 표시
                - 복구된 데이터 로드
            '''
            '''
            6-1. 카빙 기반 복구 (recall_recovery.py)
                - 원본 ukg.db와 WAL(현재/이전 세대 프레임)을 바이트 단위로 읽어 삭제 레코드 카빙
                - .recover가 찾지 못한 행을 re_WindowCapture에 추가, RecoverySource로 출처 표시
            '''
            print("\n[6-1단계] 카빙 기반 삭제 레코드 복구")
            carve_wal = remained_wal if os.path.exists(remained_wal) else original_db_path + "-wal"
            if not os.path.exists(carve_wal):
                carve_wal = None
            summary = ""
            carve_error = None
            stats = None
            try:
                from recall_recovery import merge_into_recovered_db
                stats = merge_into_recovered_db(original_db_path, carve_wal, self.recovered_db_path)
                print(f"카빙 결과: {stats}")
                summary = (f" (.recover {stats['legacy_rows']}건 + 카빙 추가 {stats['carver_added']}건"
                           f" = {stats['total']}건; 두 방식 내용 일치 {stats['found_by_both_same_content']}건,"
                           f" 같은 Id·다른 내용 {stats['found_by_both_different_content']}건;"
                           f" 카빙 추가분 중 미검증 WAL 프레임에서만 나온 행 {stats['carver_added_unverified']}건;"
                           f" 카빙 App {stats['related_added']['App']}건, Web {stats['related_added']['Web']}건,"
                           f" 관계 {stats['related_added']['AppRelation'] + stats['related_added']['WebRelation']}건 추가)")
            except Exception as e:
                print(f"카빙 복구 중 오류: {e}")
                carve_error = f"카빙 단계 실패: {e}"

            print("\n[7단계] 복구 결과 상태 표시")
            failures = [x for x in (legacy_error, legacy_wal_error, carve_error) if x]
            if carve_error and legacy_error:
                # WindowCapture 복구 방식 두 가지(.recover, 카빙)가 모두 실패
                self.on_recovery_error("복구 실패: " + "; ".join(failures))
                return
            total = stats["total"] if stats else self.count_recovered_rows()
            if failures:
                status = "부분 복구 완료"
            elif total == 0:
                status = "복구 후보 없음"
            else:
                status = "복구 완료"
            message = status + summary + ("" if not failures else " [실패 단계: " + "; ".join(failures) + "]")
            try:
                from case_workspace import record_output, OUTPUT_DIR
                if os.path.exists(self.recovered_db_path) and \
                        os.path.dirname(os.path.abspath(self.recovered_db_path)) == os.path.abspath(OUTPUT_DIR):
                    record_output(f"recovered database ({status})", self.recovered_db_path)
            except OSError as e:
                print(f"[WARN] 결과 해시 기록 실패: {e}")
            self.on_recovery_info(message, load=True, status=status)

        except Exception as e:
            error_msg = f"복구 스크립트 실행 중 예외 발생: {e}"
            print(f"\n오류: {error_msg}")
            self.error_label.setText(error_msg)
            self.error_label.show()

    def on_recovery_info(self, message, load=None, status=None):
        """
        정보 메시지를 처리합니다. status: 복구 완료 / 부분 복구 완료 / 복구 후보 없음.
        """
        self.status_label.setText(f"{status}." if status else "복구 작업 완료.")
        self.info_label.setText(message)
        self.info_label.show()
        self.error_label.hide()

        if load is None:  # 기존 스레드 신호와의 호환
            load = "성공적으로 실행되었습니다" in message
        if load:
            self.load_recovery_data()

    def count_recovered_rows(self):
        try:
            conn = sqlite3.connect(self.recovered_db_path)
            try:
                return conn.execute("SELECT count(*) FROM re_WindowCapture").fetchone()[0]
            finally:
                conn.close()
        except sqlite3.Error:
            return 0

    def on_recovery_error(self, message):
        """
        오류 메시지를 처리합니다.
        """
        self.status_label.setText("복구 작업 중 오류 발생.")
        self.error_label.setText(message)
        self.error_label.show()
        self.info_label.hide()

    def load_recovery_data(self):
        try:
            # database.py의 load_recovery_data_from_db 함수 사용
            data, headers = load_recovery_data_from_db(self.recovered_db_path)
            
            if data and headers:
                # SQLiteTableModel에 데이터와 헤더 전달
                model = SQLiteTableModel(data, headers)
                self.table_view.setModel(model)
                
                # 모델이 설정된 후 칼럼 크기 조정
                header = self.table_view.horizontalHeader()
                
                # Id, Name, AppName, TimeStamp는 내용에 맞게 자동 조절
                header.setSectionResizeMode(0, QHeaderView.ResizeToContents)  # Id
                header.setSectionResizeMode(1, QHeaderView.ResizeToContents)  # Name
                header.setSectionResizeMode(3, QHeaderView.ResizeToContents)  # AppName
                header.setSectionResizeMode(4, QHeaderView.ResizeToContents)  # TimeStamp
                
                # WindowTitle만 고정 너비로 설정
                header.setSectionResizeMode(2, QHeaderView.Fixed)
                self.table_view.setColumnWidth(2, 500)
                # RecoverySource / PageSourceCheck 열은 제목과 내용이 보이도록 사용자가 조절
                for column in range(5, len(headers)):
                    header.setSectionResizeMode(column, QHeaderView.Interactive)
                    self.table_view.resizeColumnToContents(column)
                    self.table_view.setColumnWidth(column, min(self.table_view.columnWidth(column), 220))
                
                # 레코드 수 확인
                print(f"\n데이터베이스 경로: {self.recovered_db_path}")
                print(f"쿼리 결과 레코드 수: {len(data)}")
                
                # 첫 번째 레코드 내용 출력
                if data:
                    print("\n첫 번째 레코드 내용:")
                    for i, header in enumerate(headers):
                        print(f"{header}: {data[0][i]}")
            else:
                self.error_label.setText("데이터를 불러올 수 없습니다.")
                self.error_label.show()

        except Exception as e:
            error_msg = f"데이터 로드 중 예외 발생: {e}"
            print(f"\n오류: {error_msg}")
            self.error_label.setText(error_msg)
            self.error_label.show()

    def run_wal_recovery(self, recovery_wal_path):
        """WAL 복구 스크립를 실행합니다."""
        try:
            print(f"WAL 복구 시작: {self.original_db_path}")  # 디버깅을 위한 로그 추가
            result = subprocess.run(
                [sys.executable, recovery_wal_path, self.original_db_path], 
                check=True, capture_output=True, text=True
            )
            print(result.stdout)  # 표준 출력 내용 출력
            print("WAL 복구가 완료되었습니다.")
            self.status_label.setText("WAL 복구가 완료되었습니다.")
            self.load_recovery_data()  # WAL 복구가 완료된 후 데이터 로드
        except subprocess.CalledProcessError as e:
            error_msg = f"WAL 복구 중 오류 발생: {e}\n표준 출력: {e.stdout}\n오류 출력: {e.stderr}"
            print(error_msg)  # 터미널에 오류 내용 출력
            self.error_label.setText(error_msg)
            self.error_label.show()
            self.status_label.setText("WAL 복구 중 오류가 발생했습니다.")
