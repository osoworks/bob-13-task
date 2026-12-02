#app_table.py

import os
import shutil
import subprocess
import ctypes
import json
import time
from datetime import datetime, timedelta
import pytz
from ctypes import wintypes
import pandas as pd
from PySide6.QtWidgets import QWidget, QVBoxLayout, QTableView, QLabel, QTextEdit, QSplitter, QHeaderView, QStyledItemDelegate
from PySide6.QtCore import Qt, QAbstractTableModel, QThread, Signal
from database import SQLiteTableModel, load_app_data_from_db


class SQLiteTableModel(QAbstractTableModel):
    def __init__(self, data, headers, parent=None):
        super().__init__(parent)
        self._data = data  # 데이터: 리스트 형태로 가정
        self._headers = headers  # 헤더: 리스트 형태로 가정
        self._sort_order = Qt.AscendingOrder  # 기본 정렬 순서

    def rowCount(self, parent=None):
        return len(self._data)

    def columnCount(self, parent=None):
        return len(self._headers)

    def data(self, index, role=Qt.DisplayRole):
        if not index.isValid() or role != Qt.DisplayRole:
            return None
        return self._data[index.row()][index.column()]

    def headerData(self, section, orientation, role=Qt.DisplayRole):
        if role != Qt.DisplayRole:
            return None
        if orientation == Qt.Horizontal:
            return self._headers[section]
        return section + 1

    def sort(self, column, order):
        """특정 열을 기준으로 데이터 정렬"""
        if not self._data or column < 0 or column >= len(self._headers):
            print("정렬할 수 없는 상태입니다.")
            return

        self.beginResetModel()  # 모델 리셋 시작
        self._sort_order = order

        # 데이터를 정렬 (오름차순 또는 내림차순)
        reverse = (order == Qt.DescendingOrder)
        try:
            self._data.sort(key=lambda row: row[column], reverse=reverse)
        except Exception as e:
            print(f"정렬 중 오류 발생: {e}")

        self.endResetModel()  # 모델 리셋 완료

class AppTableWidget(QWidget):
    def __init__(self, mode='analysis'):
        super().__init__()
        self.db_path = ""
        self.current_mode = mode
        self.srudb_path = None  # 초기화 추가
        self.software_path = None  # 초기화 추가
        self.foreground_cycle_time_data = None
        self.prefetch_data = None  # 추가
        self.lecmd_json_path = None  # 이번 사건의 LECmd JSON
        self.case_generation = 0  # 새 사건마다 증가: 이전 사건 스레드의 늦은 결과를 버린다
        self.setup_ui()

    def setup_ui(self):
        self.table_view = QTableView(self)
        self.info_label = QLabel("데이터를 불러올 수 없습니다.", self)
        self.info_label.setAlignment(Qt.AlignCenter)

        self.text_box1 = QTextEdit(self)
        self.text_box3 = QTextEdit(self)
        self.text_box4 = QTextEdit(self)

        for text_box in [self.text_box1, self.text_box3, self.text_box4]:
            text_box.setReadOnly(True)

        self.table_view.setSortingEnabled(True)  # 정렬 기능 활성화

        splitter = QSplitter(Qt.Horizontal)
        left_widget = QWidget()
        left_layout = QVBoxLayout()
        left_layout.addWidget(self.table_view)
        left_layout.addWidget(self.info_label)
        left_widget.setLayout(left_layout)

        right_widget = QWidget()
        right_layout = QVBoxLayout()
        right_layout.addWidget(self.text_box1)
        right_layout.addWidget(self.text_box3)
        right_layout.addWidget(self.text_box4)
        right_widget.setLayout(right_layout)

        splitter.addWidget(left_widget)
        splitter.addWidget(right_widget)
        splitter.setStretchFactor(0, 1)
        splitter.setStretchFactor(1, 1)

        main_layout = QVBoxLayout(self)
        main_layout.addWidget(splitter)
        self.info_label.hide()

    def set_db_path(self, db_path):
        if not db_path:
            print("set_db_path 호출 시 db_path가 비어 있습니다!")
            return
        self.db_path = db_path
        print(f"db_path가 설정됨: {self.db_path}")  # 디버깅용 로그
        self.load_app_data()
        if self.current_mode == 'target':  # 대상 PC 모드에서만 복사 및 파싱
            recall_load_dir = os.path.join(os.path.expanduser("~"), "Desktop", "Recall_load")
            self.copy_srum_files_and_backup(recall_load_dir)
            
            # Prefetch 데이터 로드 추가
            prefetch_dir = os.path.join(recall_load_dir, "Prefetch_Data")
            if os.path.exists(prefetch_dir):
                print(f"[DEBUG] Target 모드에서 Prefetch 데이터 로드 시작: {prefetch_dir}")
                self.load_prefetch_data(prefetch_dir)
            else:
                print(f"[DEBUG] Prefetch 디렉토리를 찾을 수 없습니다: {prefetch_dir}")

    def load_app_data(self):
        data, headers = load_app_data_from_db(self.db_path)
        if data:
            model = SQLiteTableModel(data, headers)
            self.table_view.setModel(model)
            self.table_view.hideColumn(0)
            self.table_view.hideColumn(1)

            header = self.table_view.horizontalHeader()

            # 열 크기 조정
            header.setSectionResizeMode(2, QHeaderView.Interactive)  # 3번째 열: 수동 조정 가능
            header.setSectionResizeMode(3, QHeaderView.Interactive)  # 4번째 열: 수동 조정 가능
            header.setSectionResizeMode(4, QHeaderView.Interactive)  # 5번째 열: 수동 조정 가능
            header.resizeSection(2, 440)  # 2번째 열 초기 너비 수동 설정
            header.resizeSection(3, 150)  # 3번째 열 초기 너비 수동 설정
            header.resizeSection(4, 75)  # 4번째 열 초기 너비 수동 설정

            self.table_view.resizeColumnToContents(5)  # 6번째 열: 데이터 길이에 맞춤

            # 열 정렬 활성화
            self.table_view.setSortingEnabled(True)

            # 초기 정렬 (4번 열: HourStartTimeStamp 기준 오름차순)
            self.table_view.sortByColumn(5, Qt.AscendingOrder)  # 5번째 열을 기준으로 오름차순 정렬

            self.info_label.hide()
            selection_model = self.table_view.selectionModel()
            if selection_model:
                selection_model.selectionChanged.connect(self.on_table_selection_changed)
        else:
            self.info_label.setText("데이터를 불러올 수 없습니다.")
            self.info_label.show()

    def set_csv_data(self, csv_data):
        """Main에서 로드된 CSV 데이터를 설정."""
        if csv_data is None:
            print("[DEBUG] 전달된 CSV 데이터가 None입니다.")
            return

        self.csv_data = csv_data
        print(f"[DEBUG] AppTableWidget에 CSV 데이터가 설정되었습니다. 총 {len(self.csv_data)}개의 행")

    def run_lecmd_with_path(self, recent_folder):
        """
        LECmd 실행 및 결과를 Recall_load 폴더에 저장하는 함수.
        :param recent_folder: LECmd가 처리할 Recent 파일 경로
        """
        import subprocess
        import os
        import glob
        import json

        try:
            # 실행 파일 및 출력 경로 설정
            lecmd_path = os.path.join(os.getcwd(), "LECmd.exe")
            # 사건별 출력 폴더(Recover_Output/lecmd_output)에 저장: 바탕화면 Recall_load에 쌓인
            # 다른 사건의 JSON이 섞이지 않도록 매 실행마다 비운다 (도구가 만든 폴더만)
            from case_workspace import OUTPUT_DIR
            import shutil
            recall_load_path = os.path.join(OUTPUT_DIR, "lecmd_output")
            if os.path.isdir(recall_load_path):
                shutil.rmtree(recall_load_path)
            os.makedirs(recall_load_path)
            self.lecmd_json_path = None

            # LECmd 실행 명령어 구성
            command = [lecmd_path, "-d", recent_folder, "--json", recall_load_path]
            print(f"[DEBUG] LECmd 실행 명령어: {' '.join(command)}")

            # LECmd 실행
            process = subprocess.run(command, capture_output=True, text=True)

            if process.returncode == 0:
                print("[DEBUG] LECmd 실행 성공")
                print(process.stdout)
            else:
                print(f"[ERROR] LECmd 실행 실패: {process.stderr.strip()}")
                return

            # JSON 파일 찾기
            json_files = glob.glob(os.path.join(recall_load_path, "*.json"))
            if not json_files:
                print("[ERROR] LECmd 실행 결과 JSON 파일을 찾을 수 없습니다.")
                return

            # 첫 번째 JSON 파일 선택
            json_file_path = max(json_files, key=os.path.getmtime)
            self.lecmd_json_path = json_file_path
            print(f"[DEBUG] JSON 파일 경로: {json_file_path}")

            # JSON 파일 처리
            self.process_lecmd_results(json_file_path)

        except FileNotFoundError:
            print("[ERROR] LECmd 실행 파일을 찾을 수 없습니다.")
        except Exception as e:
            print(f"[ERROR] LECmd 실행 중 오류 발생: {e}")

    def process_lecmd_results(self, json_file_path):
        """
        LECmd JSON 결과에서 SourceFile과 SourceCreated를 처리하고,
        테이블의 TimeStamp 열과 비교하여 ±1분 범위 내의 데이터를 text_box3에 출력.
        :param json_file_path: LECmd 결과 JSON 파일 경로
        """
        import json
        from datetime import datetime, timedelta
        import os

        try:
            with open(json_file_path, "r", encoding="utf-8") as f:
                json_lines = f.readlines()

            # 결과를 저장할 문자열 리스트
            result_lines = []

            # 테이블 모델 가져오기
            model = self.table_view.model()
            if model is None:
                self.text_box3.setText("[ERROR] 테이블 모델이 설정되지 않았습니다.")
                return

            # JSON 데이터 처리
            for line in json_lines:
                try:
                    # JSON 라인 파싱
                    item = json.loads(line)

                    # SourceCreated를 KST로 변환
                    utc_time = datetime.fromisoformat(item["SourceCreated"].replace("Z", "+00:00"))
                    kst_time = utc_time + timedelta(hours=9)

                    # SourceFile에서 파일명 추출 및 .lnk 제거
                    source_file_path = item["SourceFile"]
                    source_file_name = os.path.basename(source_file_path).replace(".lnk", "")

                    # 테이블 데이터와 비교
                    match_found = False
                    for row in range(model.rowCount()):
                        table_time_str = model.data(model.index(row, 5))  # TimeStamp 열
                        if table_time_str:
                            # 테이블의 TimeStamp를 offset-aware로 변환
                            table_time = datetime.strptime(table_time_str, '%Y-%m-%d %H:%M:%S')
                            table_time = table_time.replace(tzinfo=None)  # offset-naive로 변환

                            # ±1분 범위 비교
                            if abs((table_time - kst_time.replace(tzinfo=None)).total_seconds()) <= 60:
                                match_found = True
                                break

                    # 매칭 데이터가 있으면 결과에 추가
                    if match_found:
                        result_lines.append(f"파일 이름: {source_file_name}")
                        result_lines.append(f"생성 시간 (KST): {kst_time.strftime('%Y-%m-%d %H:%M:%S')}")
                        result_lines.append("-" * 50)  # 구분선

                except json.JSONDecodeError as e:
                    result_lines.append(f"[WARNING] JSON 파싱 실패: {e}")
                except Exception as e:
                    result_lines.append(f"[ERROR] JSON 처리 중 오류 발생: {e}")

            # 결과를 text_box3에 출력
            if result_lines:
                self.text_box3.setText("\n".join(result_lines))
            else:
                self.text_box3.setText("±1분 내에 매칭되는 데이터가 없습니다.")

        except FileNotFoundError:
            self.text_box3.setText("[ERROR] JSON 파일을 찾을 수 없습니다.")
        except Exception as e:
            self.text_box3.setText(f"[ERROR] JSON 결과 처리 중 오류 발생: {e}")

    def on_table_selection_changed(self, selected, deselected):
        """
        테이블 행 선택 시 Prefetch, SRUM 데이터를 처리하고, JSON 데이터와 비교하여 결과를 text_box3에 출력.
        """
        try:
            selected_indexes = self.table_view.selectionModel().selectedIndexes()
            if not selected_indexes:
                # 선택된 데이터가 없을 경우 text_box3를 초기화
                self.text_box3.setText("테이블에서 선택된 항목이 없습니다.")
                print("[DEBUG] 선택된 항목이 없습니다.")
                return

            # 선택된 데이터 가져오기
            row = selected_indexes[0].row()
            model = self.table_view.model()
            if model:
                app_path = model.data(model.index(row, 2))  # Path 열
                app_time = model.data(model.index(row, 5))  # TimeStamp 열
                print(f"[DEBUG] 선택된 테이블 데이터 - Path: {app_path}, TimeStamp: {app_time}")

                # 파일명 추출
                app_name = os.path.basename(app_path)
                print(f"[DEBUG] 추출된 파일명: {app_name}")

                # Prefetch 데이터가 있고 비어있지 않은 경우에만 필터링
                if getattr(self, 'prefetch_data', None) is not None and not self.prefetch_data.empty:
                    matching_prefetch = self.prefetch_data[
                        self.prefetch_data['ExecutableName'].str.contains(app_name, case=False, na=False, regex=False)
                    ]
                    if not matching_prefetch.empty:
                        prefetch_info = []
                        for _, row in matching_prefetch.iterrows():
                            prefetch_info.append(f"실행 파일: {row['ExecutableName']}")
                            prefetch_info.append(f"마지막 실행: {row['LastRun']}")
                            prefetch_info.append(f"로드된 파일: {row['FilesLoaded']}")
                            prefetch_info.append("-" * 50)  # 구분선

                        self.text_box1.setText("\n".join(prefetch_info))
                        print(f"[DEBUG] {app_name}에 대한 Prefetch 데이터 표시 완료")
                    else:
                        self.text_box1.setText(f"'{app_name}'에 대한 Prefetch 데이터가 없습니다.")
                        print(f"[DEBUG] {app_name}에 대한 Prefetch 데이터 없음")

                # SRUM 데이터와 비교
                if hasattr(self, 'csv_data') and self.csv_data is not None:
                    srum_data = self.get_srum_related_data(app_path, app_time)
                    self.text_box4.setText(srum_data)
                else:
                    print("[DEBUG] CSV 데이터가 AppTableWidget에 설정되지 않았습니다.")
                    self.text_box4.setText("CSV 데이터가 없습니다.")

                # JSON 데이터와 SourceCreated 비교
                if app_time:
                    table_time = datetime.strptime(app_time, '%Y-%m-%d %H:%M:%S')  # datetime 사용
                    self.compare_json_with_timestamp(table_time)
            else:
                print("[DEBUG] 모델이 설정되지 않았습니다.")

        except Exception as e:
            print(f"[ERROR] on_table_selection_changed 처리 중 오류 발생: {e}")
            self.text_box3.setText(f"[ERROR] 데이터 처리 중 오류 발생: {e}")

    def compare_json_with_timestamp(self, table_time):
        """
        테이블의 TimeStamp와 JSON 데이터의 SourceCreated를 비교하여 결과를 text_box3에 출력.
        Recall_load 폴더 아래의 JSON 파일을 읽음.
        :param table_time: 선택된 테이블의 TimeStamp (datetime 객체)
        """
        import glob
        from datetime import datetime, timedelta
        import os

        try:
            # 이번 사건에서 LECmd가 만든 JSON만 사용 (다른 사건 결과와 섞지 않음)
            json_file_path = getattr(self, "lecmd_json_path", None)
            if not json_file_path or not os.path.exists(json_file_path):
                self.text_box3.setText("이 사건의 LECmd 결과가 없습니다 (Recent 폴더 미선택 또는 LECmd 없음).")
                return
            print(f"[DEBUG] 선택된 JSON 파일 경로: {json_file_path}")

            # JSON 파일 읽기
            with open(json_file_path, "r", encoding="utf-8") as f:
                json_lines = f.readlines()

            # 결과를 저장할 문자열 리스트
            result_lines = []

            # JSON 데이터 처리
            for line in json_lines:
                try:
                    # JSON 라인 파싱
                    item = json.loads(line)

                    # SourceCreated를 KST로 변환
                    utc_time = datetime.fromisoformat(item["SourceCreated"].replace("Z", "+00:00"))
                    kst_time = utc_time + timedelta(hours=9)

                    # 테이블의 table_time을 offset-naive로 변환
                    table_time_naive = table_time.replace(tzinfo=None)
                    kst_time_naive = kst_time.replace(tzinfo=None)

                    # ±1분 범위 비교
                    if abs((table_time_naive - kst_time_naive).total_seconds()) <= 60:
                        # SourceFile에서 파일명 추출 및 .lnk 제거
                        source_file_path = item["SourceFile"]
                        source_file_name = os.path.basename(source_file_path).replace(".lnk", "")

                        # 결과 추가
                        result_lines.append(f"파일 이름: {source_file_name}")
                        result_lines.append(f"생성 시간 (KST): {kst_time.strftime('%Y-%m-%d %H:%M:%S')}")
                        result_lines.append("-" * 50)  # 구분선

                except json.JSONDecodeError as e:
                    result_lines.append(f"[WARNING] JSON 파싱 실패: {e}")
                except Exception as e:
                    result_lines.append(f"[ERROR] JSON 처리 중 오류 발생: {e}")

            # 결과를 text_box3에 출력
            if result_lines:
                self.text_box3.setText("\n".join(result_lines))
            else:
                self.text_box3.setText("±1분 내에 매칭되는 데이터가 없습니다.")

        except Exception as e:
            self.text_box3.setText(f"[ERROR] JSON 결과 처리 중 오류 발생: {e}")

    def format_seconds_to_minutes_and_seconds(self, seconds):
        """
        초 단위를 분과 초 형식으로 변환합니다.
        """
        minutes = int(seconds // 60)
        remaining_seconds = int(seconds % 60)
        return f"{minutes}분 {remaining_seconds}초"

    def get_srum_related_data(self, app_path, app_time):
        """
        CSV 데이터와 테이블 데이터를 비교하여 연관된 ForegroundCycleTime 값을 반환.
        초는 무시하고 분 단위 ±1 범위로 비교.
        """
        if not hasattr(self, 'csv_data') or self.csv_data is None:
            print("[DEBUG] CSV 데이터가 self.csv_data에 없습니다.")
            return "CSV 데이터가 없습니다."

        try:
            # 파일명만 추출
            app_file_name = os.path.basename(app_path)
            print(f"[DEBUG] 비교를 위한 파일명: {app_file_name}")

            # `ExeInfo`에서 파일명 매칭 후 명시적 복사
            # regex=False: 파일명에 들어 있는 ( ) + [ 등을 정규식으로 해석하지 않음
            filtered_data = self.csv_data[
                self.csv_data["ExeInfo"].str.contains(app_file_name, na=False, case=False, regex=False)].copy()
            if filtered_data.empty:
                print(f"[DEBUG] ExeInfo에 {app_file_name} 관련 데이터가 없습니다.")
                return "ExeInfo 데이터 없음"

            print(f"[DEBUG] ExeInfo에서 {app_file_name} 관련 데이터 필터링 완료.")
            print(filtered_data[["ExeInfo", "Timestamp", "ForegroundCycleTime"]].head())

            # 테이블의 TimeStamp를 24시간제로 변환 (초 제거) 및 KST로 설정
            if app_time:
                app_time_24h = pd.to_datetime(app_time, format='%Y-%m-%d %H:%M:%S').floor('min')
                kst_zone = pytz.timezone("Asia/Seoul")
                app_time_24h = kst_zone.localize(app_time_24h)  # KST로 타임존 설정
                print(f"[DEBUG] 테이블에서 변환된 TimeStamp (분 단위, KST): {app_time_24h}")

            # SRUM 데이터의 Timestamp를 KST로 변환 후 분 단위로 변환
            filtered_data["Timestamp_KST"] = pd.to_datetime(
                filtered_data["Timestamp"], format='%Y-%m-%d %H:%M:%S', utc=True
            ).dt.tz_convert("Asia/Seoul").dt.floor('min')  # 초 제거, 분 단위로 변환

            print(f"[DEBUG] 변환된 CSV 데이터 (분 단위):")
            print(filtered_data[["ExeInfo", "Timestamp_KST"]].head())

            # ±1분 범위로 Timestamp 비교
            matched_rows = filtered_data[
                abs((filtered_data["Timestamp_KST"] - app_time_24h).dt.total_seconds()) <= 60
                ]

            # [기존 방식] 기록 시각이 캡처와 ±1분(분 단위)인 첫 행. ForegroundCycleTime은
            # CPU 사이클 수이며(시간 아님), SRUM 기록이 어떤 기간을 집계했는지는 확정할 수 없다.
            if not matched_rows.empty:
                foreground_cycle_time_raw = matched_rows["ForegroundCycleTime"].iloc[0]
                srum_written = matched_rows["Timestamp"].iloc[0]
                print(f"[DEBUG] 매칭된 ForegroundCycleTime (원본): {foreground_cycle_time_raw}")
                legacy = (f"ForegroundCycleTime: {int(foreground_cycle_time_raw):,} CPU cycles "
                          f"(SRUM 기록 {srum_written} UTC)")
            else:
                print("[DEBUG] 일치하는 CSV 데이터가 없습니다.")
                legacy = "연관된 ForegroundCycleTime 데이터 없음"
            return legacy + "\n" + self.srum_interval_note(filtered_data, app_time)

        except Exception as e:
            print(f"[DEBUG] 데이터 처리 중 오류 발생: {e}")
            return f"데이터 처리 중 오류 발생: {e}"

    def reset_case_state(self):
        """새 사건을 열 때 호출: 진행 중인 Prefetch 분석을 끝까지 기다린 뒤 사건별 상태를 비운다."""
        analyzer = getattr(self, "prefetch_analyzer", None)
        if analyzer is not None and analyzer.isRunning():
            analyzer.wait()
        self.case_generation += 1
        self.csv_data = None
        self.prefetch_data = None
        self.lecmd_json_path = None

    def srum_interval_note(self, exe_rows, app_time):
        """[구간 기준] 캡처 이후 첫 SRUM 기록과 그 기록의 같은 실행 파일 행을 보여 준다.

        SRUM 행이 직전 기록부터 그 기록까지를 집계한다고 가정할 때의 참고 정보다. 장치가
        꺼져 있었거나 ESE 로그가 반영되지 않았을 수 있어 집계 구간은 확정되지 않는다.
        """
        if not app_time:
            return "[구간 기준] 캡처 시각 없음"
        capture = pytz.timezone("Asia/Seoul").localize(
            pd.to_datetime(app_time, format='%Y-%m-%d %H:%M:%S')).tz_convert("UTC")
        writes = sorted(pd.to_datetime(self.csv_data["Timestamp"], utc=True).dropna().unique())
        after = [t for t in writes if t >= capture.floor('min')]
        if not after:
            return f"[구간 기준] 범위 밖: 캡처 이후의 SRUM 기록이 없음 (마지막 기록 {writes[-1]:%Y-%m-%d %H:%M} UTC)" \
                if writes else "[구간 기준] SRUM 기록 없음"
        first = after[0]
        before = [t for t in writes if t < first]
        previous = f"{before[-1]:%Y-%m-%d %H:%M}" if before else "없음"
        same_minute = " · 같은 분이라 캡처 전후 판단 불가" if first == capture.floor('min') else ""
        rows = exe_rows[pd.to_datetime(exe_rows["Timestamp"], utc=True) == first]
        value = (f"ForegroundCycleTime {int(rows['ForegroundCycleTime'].iloc[0]):,} CPU cycles"
                 if not rows.empty else "이 실행 파일의 행 없음")
        return (f"[구간 기준] 캡처 이후 첫 SRUM 기록 {first:%Y-%m-%d %H:%M} UTC (직전 기록 {previous}): "
                f"{value}{same_minute}. 이 행이 캡처 시점을 포함하는지는 확정할 수 없음")

    def is_time_within_range(self, target_time, reference_time):
        """
        두 시간 간 차이가 ±1분 이내인지 확인 (초 무시).
        target_time: CSV 데이터의 TimeStamp (24시간제)
        reference_time: 테이블의 TimeStamp (24시간제)
        """
        # 시간 형식을 분 단위로 변환
        target = pd.to_datetime(target_time, format='%Y-%m-%d %H:%M:%S').floor('min')
        reference = pd.to_datetime(reference_time, format='%Y-%m-%d %H:%M:%S').floor('min')

        # 분 단위 차이 계산
        delta = abs((target - reference).total_seconds()) / 60  # 분 단위 차이
        return delta <= 1  # ±1분 조건

    def set_srum_paths(self, srudb_path, software_path):
        """SRUM 데이터 경로 설정"""
        self.srudb_path = srudb_path
        self.software_path = software_path
        print(f"[DEBUG] AppTableWidget에 SRUM 경로가 설정되었습니다: SRUDB.dat={srudb_path}, SOFTWARE={software_path}")

    def copy_srum_files_and_backup(self, destination_folder):
        """SRUM 및 SOFTWARE 파일 복사만 수행"""
        srudb_src_path = r"C:\Windows\System32\sru\SRUDB.dat"
        srudb_dst_path = os.path.join(destination_folder, "SRU_Artifacts", "SRUDB.dat")
        software_dst_path = os.path.join(destination_folder, "SRU_Artifacts", "SOFTWARE")
        srum_tool_output_dir = os.path.join(destination_folder, "Output_File")

        # SRUDB.dat 파일 복사
        try:
            os.makedirs(os.path.dirname(srudb_dst_path), exist_ok=True)
            file_data = self.read_file(srudb_src_path)
            with open(srudb_dst_path, "wb") as f:
                f.write(file_data)
            print(f"SRUDB.dat 파일 복사 완료: {srudb_dst_path}")
        except Exception as e:
            print(f"SRUDB.dat 파일 복사 실패: {e}")

        # SOFTWARE 하이브 복사
        try:
            self.backup_registry_hive(software_dst_path)
            print(f"SOFTWARE 하이브 복사 완료: {software_dst_path}")
        except Exception as e:
            print(f"SOFTWARE 하이브 복사 실패: {e}")

    def read_file(self, file_path, buffer_size=50 * 1024 * 1024):
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        GENERIC_READ = 0x80000000
        FILE_SHARE_READ = 0x00000001 | 0x00000002 | 0x00000004
        OPEN_EXISTING = 3
        FILE_FLAG_BACKUP_SEMANTICS = 0x02000000

        file_handle = kernel32.CreateFileW(
            file_path, GENERIC_READ, FILE_SHARE_READ, None, OPEN_EXISTING, FILE_FLAG_BACKUP_SEMANTICS, None
        )
        if file_handle == wintypes.HANDLE(-1).value:
            raise ctypes.WinError(ctypes.get_last_error())

        print(f"File handle obtained for {file_path}")

        buffer = ctypes.create_string_buffer(buffer_size)
        bytes_read = wintypes.DWORD(0)
        data = b""

        try:
            while True:
                success = kernel32.ReadFile(file_handle, buffer, buffer_size, ctypes.byref(bytes_read), None)
                if not success or bytes_read.value == 0:
                    break
                data += buffer.raw[:bytes_read.value]
        finally:
            kernel32.CloseHandle(file_handle)

        return data

    def load_foreground_cycle_time(self, output_csv_dir):
        try:
            # SrumECmd는 테이블별 CSV를 여러 개 만든다. ForegroundCycleTime은
            # AppResourceUseInfo에만 있으므로 그 파일(가장 최근 실행분)을 명시적으로 고른다.
            csv_files = sorted(f for f in os.listdir(output_csv_dir)
                               if f.endswith('.csv') and 'AppResourceUseInfo' in f)
            if not csv_files:
                print("AppResourceUseInfo CSV 파일이 존재하지 않습니다. SRUM 작업 실패")
                self.foreground_cycle_time_data = None
                self.csv_data = None
                return

            csv_file_path = os.path.join(output_csv_dir, csv_files[-1])
            print(f"CSV 파일 로드 중: {csv_file_path}")

            df = pd.read_csv(csv_file_path)
            print("[DEBUG] CSV 파일의 열:", df.columns.tolist())

            # TimeStamp를 24시간제로 유지
            if "Timestamp" in df.columns:
                df["Timestamp"] = pd.to_datetime(df["Timestamp"]).dt.strftime('%Y-%m-%d %H:%M:%S')

            # ForegroundCycleTime 처리 (기존 로직 유지)
            if "ForegroundCycleTime" in df.columns:
                self.foreground_cycle_time_data = df["ForegroundCycleTime"].iloc[0]
                print(f"ForegroundCycleTime: {self.foreground_cycle_time_data}")
                self.analyze_relationship()

            self.csv_data = df  # CSV 데이터를 self.csv_data에 저장
            print(f"[DEBUG] CSV 데이터 로드 성공 - 총 {len(self.csv_data)}개의 행")

        except Exception as e:
            print(f"ForegroundCycleTime 값을 로드하는 중 오류 발생: {e}")
            self.foreground_cycle_time_data = None
            self.csv_data = None

    def analyze_relationship(self):
        if self.foreground_cycle_time_data is None:
            print("ForegroundCycleTime 데이터가 없습니다.")
            return

        print(f"ForegroundCycleTime: {self.foreground_cycle_time_data}와 App 데이터를 연관 분석합니다.")

    def is_admin(self):
        try:
            return ctypes.windll.shell32.IsUserAnAdmin()
        except:
            return False

    def backup_registry_hive(self, dst_path):
        try:
            os.makedirs(os.path.dirname(dst_path), exist_ok=True)
            command = f'reg save HKLM\\SOFTWARE "{dst_path}" /y'
            result = subprocess.run(command, shell=True, text=True, encoding="cp949", capture_output=True)

            if result.returncode == 0:
                print(result.stdout)
                print("SOFTWARE 하이브가 성공적으로 백업되었습니다.")
            else:
                print(result.stderr)
                print("SOFTWARE 하이브 백업 중 오류 발생.")
        except subprocess.CalledProcessError as e:
            print(f"레지스트리 하이브 백업 중 예외 발생: {e}")

    def analyze_srum_data_for_analysis_mode(self):
        """분석 PC 모드 전용 SRUM 데이터 처리"""
        if not self.srudb_path or not self.software_path:
            print("SRUDB.dat 및 SOFTWARE 파일이 모두 지정되어야 합니다.")
            return

        print("분석 PC 모드에서 SRUM 데이터 처리를 시작합니다.")

        # 출력 디렉터리 생성
        output_folder = os.path.join(os.path.dirname(self.srudb_path), "Output_File")
        os.makedirs(output_folder, exist_ok=True)
        self.csv_data = None  # 이전 사건의 SRUM 결과가 남지 않도록

        # SrumECmd.exe 실행 경로
        srum_tool_path = os.path.join(os.getcwd(), "SrumECmd.exe")
        if not os.path.exists(srum_tool_path):
            print(f"SrumECmd.exe 파일이 {srum_tool_path} 경로에 존재하지 않습니다.")
            self.load_srum_with_dissect(output_folder)
            return

        # 실행 명령어 생성
        command = [
            srum_tool_path,
            "-f", self.srudb_path,
            "-r", self.software_path,
            "--csv", output_folder
        ]

        print(f"실행할 명령어: {' '.join(command)}")

        # 명령어 실행 (subprocess 사용)
        try:
            process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)

            # 명령어 실행 후 바로 종료 (출력은 로그에 저장되지 않음)
            process.wait()  # 이 라인 추가로 프로세스 종료를 기다림

            if process.returncode == 0:
                print("SrumECmd 실행 완료")
                # ForegroundCycleTime 데이터 로드
                self.load_foreground_cycle_time(output_folder)
            else:
                print("SrumECmd 실행 실패")

        except Exception as e:
            print(f"SrumECmd 실행 중 오류 발생: {e}")

        if getattr(self, "csv_data", None) is None:
            self.load_srum_with_dissect(output_folder)

    def load_srum_with_dissect(self, output_folder):
        """SrumECmd가 없거나 실패했을 때(예: Windows 10 호스트의 Windows 11 SRUDB.dat) 대체 파서 사용."""
        try:
            from srum_reader import write_app_resource_csv, OUTPUT_NAME
            target = os.path.join(output_folder, OUTPUT_NAME)
            if not os.path.exists(target):
                write_app_resource_csv(self.srudb_path, output_folder)
            print(f"dissect.esedb로 SRUM AppResourceUseInfo 추출: {target}")
            self.load_foreground_cycle_time(output_folder)
        except ImportError:
            print("SrumECmd 결과가 없고 dissect.esedb도 설치되어 있지 않습니다 (pip install dissect.esedb).")
        except Exception as e:
            print(f"dissect.esedb SRUM 추출 실패: {e}")

    def load_prefetch_data(self, prefetch_dir=None):
        """Prefetch 파일 로드 및 분석"""
        try:
            if not prefetch_dir:
                print("Prefetch 디렉토리가 지정되지 않았습니다.")
                return
                # PECmd 실행 파일 경로 확인
            pecmd_path = os.path.join(os.getcwd(), "PECmd.exe")
            if not os.path.exists(pecmd_path):
                print("PECmd.exe가 현재 디렉토리에 없습니다.")
                return
                # 현재 작업 디렉토리에 결과 저장
            # 사건별 출력 폴더(Recover_Output/prefetch_output): 다음 사건을 열면 cases/로 보존된다
            from case_workspace import OUTPUT_DIR
            pecmd_dir = os.path.join(OUTPUT_DIR, "prefetch_output")
            os.makedirs(pecmd_dir, exist_ok=True)
            output_csv = os.path.join(pecmd_dir, "prefetch_result.csv")
            timeline_csv = os.path.join(pecmd_dir, "prefetch_result_Timeline.csv")

            # 기존 CSV 파일 제거
            if os.path.exists(output_csv):
                os.remove(output_csv)
            if os.path.exists(timeline_csv):
                os.remove(timeline_csv)
                print(f"[DEBUG] Prefetch 분석 결과 저장 경로: {output_csv}")

                # PECmd 분석 스레드 생성 및 시작
            self.prefetch_analyzer = PrefetchAnalyzer(pecmd_path, prefetch_dir, pecmd_dir)
            generation = self.case_generation
            self.prefetch_analyzer.finished.connect(
                lambda ok, msg, g=generation, csv=output_csv: self.on_prefetch_analysis_complete(ok, msg, g, csv))
            self.prefetch_analyzer.start()
        except Exception as e:
           print(f"Prefetch 데이터 로드 중 오류 발생: {e}")

    def on_prefetch_analysis_complete(self, success, message, generation=None, output_csv=None):
        """Prefetch 분석이 완료되면 호출되는 콜백"""
        print(f"[DEBUG] Prefetch 분석 완료: {message}")  # 디버그 메시지 추가
        if generation is not None and generation != self.case_generation:
            print("[DEBUG] 이전 사건의 Prefetch 결과이므로 무시합니다.")
            return
        if success:
            try:
                output_csv = output_csv or os.path.join(os.getcwd(), "prefetch_result.csv")
                if os.path.exists(output_csv):
                    df = pd.read_csv(output_csv)

                    # FilesLoaded 컬럼의 내용을 줄바꿈으로 분리
                    def format_files_loaded(files):
                        if pd.isna(files):  # null 값 처리
                            return files
                        return files.replace(", ", ",\n")
                    
                    # FilesLoaded 컬럼 수정
                    df['FilesLoaded'] = df['FilesLoaded'].apply(format_files_loaded)
                    
                    # 수정된 데이터 저장
                    # Keep the parser output unchanged; format only the in-memory view.                   
                    self.prefetch_data = df[['ExecutableName', 'LastRun', 'FilesLoaded']]

                    # text_box1에 Prefetch 데이터 표시
                    prefetch_info = []
                    for _, row in self.prefetch_data.iterrows():
                        prefetch_info.append(f"실행 파일: {row['ExecutableName']}")
                        prefetch_info.append(f"마지막 실행: {row['LastRun']}")
                        prefetch_info.append(f"로드된 파일: {row['FilesLoaded']}")
                        prefetch_info.append("-" * 50)  # 구분선

                    self.text_box1.setText("\n".join(prefetch_info))
                    print("[DEBUG] Prefetch 데이터를 text_box1에 표시 완료")
                else:
                    error_msg = "Prefetch 분석 결과 파일을 찾을 수 없습니다."
                    print(f"[DEBUG] {error_msg}")
                    self.text_box1.setText(error_msg)
            except Exception as e:
                error_msg = f"결과 처리 중 오류 발생: {e}"
                print(f"[DEBUG] {error_msg}")
                self.text_box1.setText(error_msg)
        else:
            error_msg = f"Prefetch 분석 실패: {message}"
            print(f"[DEBUG] {error_msg}")
            self.text_box1.setText(error_msg)

    def create_prefetch_summary(self):
        """Prefetch 데이터 요약 생성"""
        if self.prefetch_data is None or self.prefetch_data.empty:
            return "Prefetch 데이터가 없습니다."
        try:
            # 전체 Prefetch 파일 수
            total_files = len(self.prefetch_data)

            # 실행 횟수 기준 상위 10개 프로그램
            top_programs = self.prefetch_data.nlargest(10, 'Run Count')

            # 최근 실행된 순서로 정렬
            recent_runs = self.prefetch_data.sort_values('Last Run Time', ascending=False).head(10)
            summary = f"[Prefetch 분석 결과]\n\n"
            summary += f"총 Prefetch 파일 수: {total_files}\n\n"

            summary += "자주 실행된 프로그램 (상위 10개):\n"
            summary += "-" * 50 + "\n"
            for _, row in top_programs.iterrows():
                summary += f"프로그램: {row['Filename']}\n"
                summary += f"실행 횟수: {row['Run Count']}\n"
                summary += f"마지막 실행: {row['Last Run Time']}\n"
                summary += "-" * 50 + "\n"

            summary += "\n최근 실행된 프로그램 (상위 10개):\n"
            summary += "-" * 50 + "\n"
            for _, row in recent_runs.iterrows():
                summary += f"프로그램: {row['Filename']}\n"
                summary += f"실행 시각: {row['Last Run Time']}\n"
                summary += f"실행 횟수: {row['Run Count']}\n"
                summary += "-" * 50 + "\n"
                return summary
        except Exception as e:
            return f"요약 생성 중 오류 발생: {e}"

    def update_prefetch_info(self):
        """선택된 항목의 Prefetch 정보를 UI에 표시"""
        if self.prefetch_data is not None and not self.prefetch_data.empty:
            selected_indexes = self.table_view.selectionModel().selectedIndexes()
            if selected_indexes:
                row = selected_indexes[0].row()
                model = self.table_view.model()
                if model:
                    app_path = model.data(model.index(row, 2))  # Path 열
                    app_name = os.path.basename(app_path)

                    # Prefetch 데이터에서 관련 정보 찾기
                    matching_prefetch = self.prefetch_data[
                        self.prefetch_data['Filename'].str.contains(app_name, case=False, na=False)
                    ]

                    if not matching_prefetch.empty:
                        prefetch_info = (
                            f"선택된 프로그램의 Prefetch 정보:\n"
                            f"실행 횟수: {matching_prefetch['Run Count'].iloc[0]}\n"
                            f"마지막 실행: {matching_prefetch['Last Run Time'].iloc[0]}\n"
                            f"생성 시간: {matching_prefetch['Created Time'].iloc[0]}"
                        )
                        self.text_box3.setText(prefetch_info)
                    else:
                        self.text_box3.setText("선택된 프로그램의 Prefetch 데이터가 없습니다.")

class PrefetchAnalyzer(QThread):
    finished = Signal(bool, str)
    def __init__(self, pecmd_path, prefetch_dir, pecmd_dir):
        super().__init__()
        self.pecmd_path = pecmd_path
        self.prefetch_dir = prefetch_dir
        self.pecmd_dir = pecmd_dir
    def run(self):
        try:
            command = [
                self.pecmd_path,
                "-d", self.prefetch_dir,
                "--csv", self.pecmd_dir,
                "--csvf", "prefetch_result.csv"
            ]

            print(f"[DEBUG] 실행할 명령어: {' '.join(command)}")

            process = subprocess.Popen(
                command,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
                text=True
            )

            process.wait()

            stderr = process.stderr.read()
            if stderr:
                print(f"[PECmd Error] {stderr}")

            return_code = process.poll()
            if return_code == 0:
                print("[DEBUG] PECmd 실행 성공")

                # CSV 파일 수정 - UTC+9 적용
                csv_path = os.path.join(self.pecmd_dir, "prefetch_result.csv")
                if os.path.exists(csv_path):
                    df = pd.read_csv(csv_path)
                    if "LastRun" in df.columns:  # Last Run Time 컬럼이 있는지 확인
                        # UTC+9 적용
                        df["LastRun"] = pd.to_datetime(df["LastRun"]).dt.tz_localize('UTC').dt.tz_convert('Asia/Seoul').dt.strftime('%Y-%m-%d %H:%M:%S')
                        # 수정된 데이터 저장
                        df.to_csv(csv_path, index=False)
                        print("[DEBUG] CSV 파일의 Last Run Time에 UTC+9 적용 완료")

                self.finished.emit(True, "Prefetch 분석 완료")
            else:
                print(f"[DEBUG] PECmd 실행 실패 (return code: {return_code})")
                self.finished.emit(False, f"Prefetch 분석 실패 (return code: {return_code})")

        except Exception as e:
            print(f"[DEBUG] PECmd 실행 중 예외 발생: {str(e)}")
            self.finished.emit(False, f"오류 발생: {str(e)}")