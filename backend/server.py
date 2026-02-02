"""
OCR API 服務
- /ocr: RapidOCR 中文辨識
- /mrz: FastMRZ 護照辨識
"""
from fastapi import FastAPI, UploadFile, File, HTTPException
from fastapi.responses import JSONResponse
import tempfile
import os
import re

# RapidOCR
try:
    from rapidocr_onnxruntime import RapidOCR
except ImportError:
    print("Warning: rapidocr_onnxruntime not installed.")
    RapidOCR = None

try:
    from opencc import OpenCC
except ImportError:
    print("Warning: opencc not installed.")
    OpenCC = None

# FastMRZ
try:
    from fastmrz import FastMRZ
    fast_mrz = FastMRZ()
    HAS_FASTMRZ = True
except ImportError:
    print("Warning: FastMRZ not installed.")
    HAS_FASTMRZ = False

app = FastAPI(title="OCR API", version="1.0")

# 設定 CORS
from fastapi.middleware.cors import CORSMiddleware
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # 在生產環境建議設定為特定網域
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# 初始化
if RapidOCR:
    ocr_engine = RapidOCR()
else:
    ocr_engine = None

if OpenCC:
    cc = OpenCC('s2t')
else:
    cc = None

def to_traditional(text):
    if cc:
        return cc.convert(text)
    return text

# ==========================================
# 日誌設定
# ==========================================
import json
import shutil
from datetime import datetime
from pathlib import Path

LOG_DIR = Path("logs")
IMG_DIR = LOG_DIR / "images"
JSON_DIR = LOG_DIR / "json"

IMG_DIR.mkdir(parents=True, exist_ok=True)
JSON_DIR.mkdir(parents=True, exist_ok=True)

def save_log(file_path: str, result_data: dict):
    """儲存辨識紀錄"""
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    filename = Path(file_path).name
    if not filename.lower().endswith(('.jpg', '.png', '.jpeg')):
         filename += ".jpg"
         
    # 儲存圖片
    saved_img_path = IMG_DIR / f"{timestamp}_{filename}"
    shutil.copy(file_path, saved_img_path)
    
    # 儲存 JSON
    saved_json_path = JSON_DIR / f"{timestamp}_{filename}.json"
    with open(saved_json_path, "w", encoding="utf-8") as f:
        json.dump(result_data, f, ensure_ascii=False, indent=2)
        
    return str(saved_img_path), str(saved_json_path)

@app.get("/logs")
async def get_logs():
    """取得歷史紀錄清單"""
    logs = []
    # 依時間倒序遍歷 JSON 檔
    for json_file in sorted(JSON_DIR.glob("*.json"), reverse=True):
        try:
            with open(json_file, "r", encoding="utf-8") as f:
                data = json.load(f)
            
            # 對應的圖片路徑
            img_name = json_file.stem
            
            logs.append({
                "timestamp": json_file.stem.split("_")[0] + "_" + json_file.stem.split("_")[1],
                "filename": json_file.name,
                "data": data
            })
        except Exception as e:
            print(f"Error reading log {json_file}: {e}")
            
    return logs[:50]  # 只回傳最近 50 筆

# Mount static files for images
from fastapi.staticfiles import StaticFiles
app.mount("/log_images", StaticFiles(directory="logs/images"), name="log_images")

# ==========================================
# Health 端點
# ==========================================
@app.get("/health")
async def health_check():
    """健康檢查"""
    return {
        "status": "ok",
        "fastmrz": HAS_FASTMRZ,
        "rapidocr": ocr_engine is not None
    }

# ==========================================
# 證件類型檢測
# ==========================================
TWN_ID_TRIGGERS = ["國民身分證", "身分證", "NATIONAL", "IDENTITY"]
TWN_HEALTH_TRIGGERS = ["全民健康保險", "健保卡", "健保", "NHI"]

def detect_document_type(text):
    """檢測證件類型"""
    text_upper = text.upper()
    text_no_space = text.replace(" ", "").replace("\n", "")
    
    # 健保卡（優先，因為可能包含其他關鍵字）
    if any(t in text for t in TWN_HEALTH_TRIGGERS) or "全民健康" in text:
        return "twn_health"
    
    # 台灣身分證（非護照）
    if any(t in text for t in TWN_ID_TRIGGERS) and "PASSPORT" not in text_upper:
        return "twn_id"
    
    # 澳門護照（優先判斷，因為包含"中華人民共和國"）
    if "澳門特別行政區" in text or "MACAU" in text_upper or "MACAO" in text_upper:
        return "mo_passport"
    
    # 香港護照（優先判斷，因為包含"中華人民共和國"）
    if "香港特別行政區" in text or (("HONG" in text_upper and "KONG" in text_upper) or "HONGKONG" in text_no_space.upper()):
        return "hk_passport"
    
    # 中華人民共和國護照（中國大陸）- 優先於台灣護照，因為 PEOPLESREPUBLICOFCHINA 包含 REPUBLICOFCHINA
    if "中华人民共和国" in text or "中華人民共和國" in text or "PEOPLESREPUBLICOFCHINA" in text_no_space.upper():
        return "chn_passport"
    
    # 中華民國護照（台灣）- 必須有 "中華民國" 且不包含 "人民"
    if ("中華民國" in text and "人民" not in text) or ("REPUBLICOFCHINA" in text_no_space.upper() and "PEOPLES" not in text_no_space.upper()):
        if "PASSPORT" in text_upper:
            return "twn_passport"
    
    # 國際護照（其他國家）
    # 國際護照（其他國家或地區、旅行證件）
    # P< (Passport), V< (Visa), I< (ID card/Doc), D< (Driver/Doc)
    if "PASSPORT" in text_upper or "P<" in text or "V<" in text or "I<" in text or "D<" in text:
        return "international_passport"
    if "HONG KONG" in text_upper or "IDENTITY" in text_upper or "MACAO" in text_upper:
         return "international_passport"
    
    return "unknown"

# ==========================================
# OCR 端點
# ==========================================
@app.post("/ocr")
async def ocr_recognize(file: UploadFile = File(...)):
    """RapidOCR 辨識"""
    if not ocr_engine:
         return JSONResponse({"success": False, "error": "RapidOCR not initialized"})

    try:
        # 儲存上傳檔案
        with tempfile.NamedTemporaryFile(delete=False, suffix=".jpg") as tmp:
            content = await file.read()
            tmp.write(content)
            tmp_path = tmp.name
        
        # OCR 辨識
        result, _ = ocr_engine(tmp_path)
        os.unlink(tmp_path)
        
        if not result:
            return JSONResponse({"success": False, "error": "OCR 無法辨識"})
        
        # 處理結果
        lines = [to_traditional(line[1]) for line in result]
        full_text = "\n".join(lines)
        
        # 檢測證件類型
        doc_type = detect_document_type(full_text)
        
        # 解析資料
        data = parse_document(doc_type, full_text, lines)
        
        return JSONResponse({
            "success": True,
            "doc_type": doc_type,
            "data": data,
            "raw_text": full_text
        })
        
    except Exception as e:
        return JSONResponse({"success": False, "error": str(e)})

# ==========================================
# MRZ 姓名解析
# ==========================================
def fix_mrz_name(name):
    """修正 MRZ 姓名中的 OCR 誤識別"""
    # 數字轉字母
    name = name.replace('1', 'I').replace('0', 'O')
    # K 可能是 < 的誤識別，移除結尾連續的 K
    name = re.sub(r'K+$', '', name)
    # 移除結尾重複 3 次以上的相同字母
    name = re.sub(r'(.)\1{2,}$', '', name)
    return name.strip()

def parse_mrz_name(mrz_text):
    """從 MRZ 原文解析姓名"""
    if not mrz_text:
        return "", ""
    
    lines = mrz_text.strip().split('\n')
    if not lines:
        return "", ""
    
    line1 = lines[0].strip()
    
    # 找 P< 或 P+字母 開頭的位置（如 P<, PM, PO）
    p_pos = -1
    for i, char in enumerate(line1):
        if char == 'P' and i + 1 < len(line1):
            next_char = line1[i + 1]
            if next_char == '<' or next_char.isalpha():
                p_pos = i
                break
    
    if p_pos == -1:
        return "", ""
    
    # 判斷類型長度：P< = 2, PM = 2
    type_len = 2
    
    # 國碼 = 3 位
    name_start = p_pos + type_len + 3
    if len(line1) < name_start:
        return "", ""
    
    name_part = line1[name_start:].rstrip('<')
    
    # 用 << 分隔姓和名
    if '<<' in name_part:
        parts = name_part.split('<<', 1)
        surname = parts[0].replace('<', ' ').strip()
        given_name = parts[1].replace('<', ' ').strip() if len(parts) > 1 else ""
    else:
        surname = name_part.replace('<', ' ').strip()
        given_name = ""
    
    # 修正數字誤識別
    surname = fix_mrz_name(surname)
    given_name = fix_mrz_name(given_name)
    
    return surname, given_name

# ==========================================
# MRZ 端點
# ==========================================
@app.post("/mrz")
async def mrz_recognize(file: UploadFile = File(...)):
    """FastMRZ 護照辨識"""
    if not HAS_FASTMRZ:
        return JSONResponse({"success": False, "error": "FastMRZ 未安裝"})
    
    try:
        # 儲存上傳檔案
        with tempfile.NamedTemporaryFile(delete=False, suffix=".jpg") as tmp:
            content = await file.read()
            tmp.write(content)
            tmp_path = tmp.name
        
        # MRZ 辨識
        result = fast_mrz.get_details(tmp_path)
        os.unlink(tmp_path)
        
        if not result:
            return JSONResponse({"success": False, "error": "MRZ 無法辨識"})
        
        # 從 MRZ 原文解析姓名（更準確）
        mrz_text = result.get("mrz_text", "")
        surname, given_name = parse_mrz_name(mrz_text)
        
        # 解析 MRZ 結果
        data = {
            "passport_no": result.get("document_number", ""),
            "surname": surname or result.get("surname", ""),
            "given_names": given_name or result.get("given_name", ""),
            "nationality": result.get("nationality_code", ""),
            "birth_date": result.get("birth_date", ""),
            "sex": result.get("sex", ""),
            "expiry_date": result.get("expiry_date", "")
        }
        
        # 組合姓名
        if data["surname"] or data["given_names"]:
            data["eng_name"] = f"{data['surname']} {data['given_names']}".strip()
        
        return JSONResponse({
            "success": True,
            "doc_type": "international_passport",
            "data": data,
            "mrz_text": mrz_text,
            "debug": {
                "fastmrz_surname": result.get("surname", ""),
                "fastmrz_given_name": result.get("given_name", ""),
                "parsed_surname": surname,
                "parsed_given_name": given_name
            }
        })
        
    except Exception as e:
        return JSONResponse({"success": False, "error": str(e)})

# ==========================================
# 自動偵測端點
# ==========================================
@app.post("/auto")
async def auto_recognize(file: UploadFile = File(...)):
    """自動偵測證件類型並辨識"""
    if not ocr_engine:
         return JSONResponse({"success": False, "error": "RapidOCR not initialized"})
         
    try:
        # 先用 OCR 辨識取得文字
        with tempfile.NamedTemporaryFile(delete=False, suffix=".jpg") as tmp:
            content = await file.read()
            tmp.write(content)
            tmp_path = tmp.name
        
        # OCR 辨識
        result, _ = ocr_engine(tmp_path)
        
        if not result:
            os.unlink(tmp_path)
            return JSONResponse({"success": False, "error": "OCR 無法辨識"})
        
        lines = [to_traditional(line[1]) for line in result]
        full_text = "\n".join(lines)
        doc_type = detect_document_type(full_text)
        
        # 國際護照使用 MRZ
        if doc_type == "international_passport":
            mrz_text = ""
            surname = ""
            given_name = ""
            passport_no = ""
            nationality = ""
            method = "ocr"
            fastmrz_success = False
            
            # 1. 先嘗試 FastMRZ
            fastmrz_status = "not_available"
            if HAS_FASTMRZ:
                try:
                    import sys, io
                    old_stdout, old_stderr = sys.stdout, sys.stderr
                    sys.stdout = sys.stderr = io.StringIO()
                    try:
                        mrz_result = fast_mrz.get_details(tmp_path)
                    finally:
                        sys.stdout, sys.stderr = old_stdout, old_stderr
                    fastmrz_status = mrz_result.get("status", "no_status") if mrz_result else "no_result"
                    if mrz_result and mrz_result.get("mrz_text") and mrz_result.get("status") == "SUCCESS":
                        mrz_text = mrz_result.get("mrz_text", "")
                        surname, given_name = parse_mrz_name(mrz_text)
                        passport_no = mrz_result.get("document_number", "")
                        nationality = mrz_result.get("nationality_code", "")
                        if surname:
                            method = "fastmrz"
                            fastmrz_success = True
                except Exception as e:
                    fastmrz_status = f"error: {str(e)}"
            
            # 如果沒有國籍，從 OCR 的 MRZ 行取
            if not nationality:
                for line in lines:
                    clean_line = line.strip().upper()
                    if clean_line.startswith('P') and '<<' in clean_line and len(clean_line) > 15:
                        p_pos = clean_line.find('P')
                        if p_pos >= 0 and len(clean_line) >= p_pos + 5:
                            nationality = fix_mrz_name(clean_line[p_pos + 2:p_pos + 5])
                        break
            
            # 國籍是 CHN 時，需區分中國護照、香港文件、澳門文件
            if nationality == "CHN":
                # 檢查是否為香港或澳門文件 (Document of Identity 可能標示 CHN 但有 HONG KONG 字樣)
                is_hk = "HONG KONG" in full_text.upper() or "HONGKONG" in full_text.upper()
                is_mac = "MACAO" in full_text.upper() or "MACAU" in full_text.upper()
                
                if is_hk:
                     doc_type = "hk_passport"
                     # Prepare MRZ data
                     mrz_data_dict = {}
                     if mrz_result and mrz_result.get("status") == "SUCCESS":
                          mrz_data_dict = {
                              "passport_no": mrz_result.get("document_number"),
                              "surname": surname,
                              "given_name": given_name
                          }
                     data = parse_hk_passport(re.sub(r'[\s\.\-\_]+', '', full_text).upper(), lines, mrz_data=mrz_data_dict)
                     
                     current_method = "fastmrz" if (mrz_data_dict and mrz_data_dict.get("passport_no")) else "ocr"
                     response_data = {
                        "success": True,
                        "doc_type": doc_type,
                        "method": current_method,
                        "data": data,
                        "raw_text": full_text
                     }
        
                
                elif is_mac:
                     doc_type = "mo_passport"
                     # Prepare MRZ data
                     mrz_data_dict = {}
                     if mrz_result and mrz_result.get("status") == "SUCCESS":
                          mrz_data_dict = {
                              "passport_no": mrz_result.get("document_number"),
                              "surname": surname,
                              "given_name": given_name
                          }
                     data = parse_mo_passport(re.sub(r'[\s\.\-\_]+', '', full_text).upper(), lines, mrz_data=mrz_data_dict)
                     
                     current_method = "fastmrz" if (mrz_data_dict and mrz_data_dict.get("passport_no")) else "ocr"
                     response_data = {
                        "success": True,
                        "doc_type": doc_type,
                        "method": current_method,
                        "data": data,
                        "raw_text": full_text
                     }
                     save_log(tmp_path, response_data)
                     os.unlink(tmp_path)
                     return JSONResponse(response_data)

                # 否則作為標準中國護照處理
                else: 
                    doc_type = "chn_passport"
                    
                    # Prepare MRZ data if available
                    mrz_data_dict = {}
                    if mrz_result and mrz_result.get("status") == "SUCCESS":
                         mrz_data_dict = {
                             "passport_no": mrz_result.get("document_number"),
                             "surname": surname,
                             "given_name": given_name
                         }
    
                    data = parse_chn_passport(re.sub(r'[\s\.\-\_]+', '', full_text).upper(), lines, mrz_data=mrz_data_dict)
                    
                    # Check method
                    current_method = "fastmrz" if (mrz_data_dict and mrz_data_dict.get("passport_no")) else "ocr"
                    
                    response_data = {
                        "success": True,
                        "doc_type": doc_type,
                        "method": current_method,
                        "data": data,
                        "raw_text": full_text
                    }
                    save_log(tmp_path, response_data)
                    os.unlink(tmp_path)
                    return JSONResponse(response_data)
            
            # 國籍是 HKG 時，轉為 hk_passport 處理
            elif nationality == "HKG":
                doc_type = "hk_passport"
                
                # Prepare MRZ data
                mrz_data_dict = {}
                if mrz_result and mrz_result.get("status") == "SUCCESS":
                     mrz_data_dict = {
                         "passport_no": mrz_result.get("document_number"),
                         "surname": surname,
                         "given_name": given_name
                     }
                     
                data = parse_hk_passport(re.sub(r'[\s\.\-\_]+', '', full_text).upper(), lines, mrz_data=mrz_data_dict)
                
                # Check method
                current_method = "fastmrz" if (mrz_data_dict and mrz_data_dict.get("passport_no")) else "ocr"
                
                response_data = {
                    "success": True,
                    "doc_type": doc_type,
                    "method": current_method,
                    "data": data,
                    "raw_text": full_text
                }
                save_log(tmp_path, response_data)
                os.unlink(tmp_path)
                return JSONResponse(response_data)
                
            # 國籍是 MAC 時，轉為 mo_passport 處理
            elif nationality == "MAC":
                doc_type = "mo_passport"
                
                # Prepare MRZ data
                mrz_data_dict = {}
                if mrz_result and mrz_result.get("status") == "SUCCESS":
                     mrz_data_dict = {
                         "passport_no": mrz_result.get("document_number"),
                         "surname": surname,
                         "given_name": given_name
                     }

                data = parse_mo_passport(re.sub(r'[\s\.\-\_]+', '', full_text).upper(), lines, mrz_data=mrz_data_dict)
                
                # Check method
                current_method = "fastmrz" if (mrz_data_dict and mrz_data_dict.get("passport_no")) else "ocr"
                
                response_data = {
                    "success": True,
                    "doc_type": doc_type,
                    "method": current_method,
                    "data": data,
                    "raw_text": full_text
                }
                save_log(tmp_path, response_data)
                os.unlink(tmp_path)
                return JSONResponse(response_data)

            # 強制檢查：如果沒有國籍資訊，但內文有 HONG KONG 或 MACAU，直接導向
            if not nationality:
                is_hk = "HONG KONG" in full_text.upper() or "HONGKONG" in full_text.upper() or "IDENTITY" in full_text.upper()
                is_mac = "MACAO" in full_text.upper() or "MACAU" in full_text.upper()
                
                if is_hk:
                     doc_type = "hk_passport"
                     # MRZ data unknown, pass empty
                     data = parse_hk_passport(re.sub(r'[\s\.\-\_]+', '', full_text).upper(), lines)
                     response_data = {
                        "success": True, "doc_type": doc_type, "method": "ocr", "data": data, "raw_text": full_text
                     }
                     save_log(tmp_path, response_data)
                     os.unlink(tmp_path)
                     return JSONResponse(response_data)
                elif is_mac:
                     doc_type = "mo_passport"
                     # MRZ data unknown, pass empty
                     data = parse_mo_passport(re.sub(r'[\s\.\-\_]+', '', full_text).upper(), lines)
                     response_data = {
                        "success": True, "doc_type": doc_type, "method": "ocr", "data": data, "raw_text": full_text
                     }
                     save_log(tmp_path, response_data)
                     os.unlink(tmp_path)
                     return JSONResponse(response_data)
            
            # Remove early unlink here to keep file for fallback OCR logging
            # os.unlink(tmp_path) <--- REMOVED
            
            # 2. FastMRZ 失敗時，全部用 OCR
            chn_name = ""
            eng_name_ocr = ""
            passport_no_ocr = ""
            
            if not fastmrz_success:
                # 從 OCR 找國籍（從 MRZ 行）
                for line in lines:
                    clean_line = line.strip().upper()
                    if clean_line.startswith('P') and '<<' in clean_line and len(clean_line) > 15:
                        # 嘗試從這行 MRZ 解析英文姓名
                        if not eng_name_ocr:
                            mrz_surname, mrz_given = parse_mrz_name(clean_line.replace(' ', ''))
                            if mrz_surname:
                                eng_name_ocr = f"{mrz_surname} {mrz_given}".strip()
                        
                        # 解析國籍
                        p_pos = clean_line.find('P')
                        if p_pos >= 0 and len(clean_line) >= p_pos + 5:
                            nationality = fix_mrz_name(clean_line[p_pos + 2:p_pos + 5])
                        break
                
                # 中文姓名
                exclude_names = ["中华", "人民", "共和国", "护照", "護照", "姓名", "性别", "出生", "签发", 
                                 "中國", "新疆", "公安部", "管理局", "四川", "移民", "河南", "廣東", "北京",
                                 "香港", "澳門", "特別", "行政", "日本", "日本國", "JAPAN", "外務", "大臣", "旅券"]
                chn_name_idx = -1
                for i, line in enumerate(lines):
                    clean_line = line.strip()
                    if re.match(r'^[\u4e00-\u9fa5·\.]{2,15}$', clean_line):
                        if not any(ex in clean_line for ex in exclude_names):
                            chn_name = clean_line
                            chn_name_idx = i
                            break
                
                # 英文姓名從中文姓名下一行找
                if chn_name_idx >= 0:
                    for j in range(chn_name_idx + 1, min(chn_name_idx + 3, len(lines))):
                        next_line = lines[j].strip()
                        if re.match(r'^[A-Z]+[,\.]\s*[A-Z]+$', next_line):
                            eng_name_ocr = next_line.replace(",", " ").replace(".", " ").strip()
                            eng_name_ocr = " ".join(eng_name_ocr.split())
                            break
                
                # 護照號碼從 OCR 找 (支援 1碼英文+8碼數字 或 2碼英文+7碼數字)
                print("DEBUG: Checking lines for passport number...")
                potential_matches = []
                for line in lines:
                    # 嘗試匹配常見格式
                    # 日本: 2英+7數 (TR0001927, MJ4564879)
                    # 台灣/韓國: 1英+8數 (E01234567, M123A4567)
                    # 注意：韓國舊版是 M+8數字，新版可能是 M+3數字+1英+4數字 等混雜格式，這裡先放寬為 1英+8混雜
                    match = re.search(r'\b([A-Z]{1,2}[A-Z0-9]{7,8})\b', line.strip().upper())
                    
                    if match:
                        candidate = match.group(1)
                        potential_matches.append(candidate)
                        # 簡單過濾：必須包含至少一個數字
                        if any(c.isdigit() for c in candidate):
                             passport_no_ocr = candidate
                             print(f"DEBUG: Found match: {candidate}")
                             break
                
                # Update debug info
                if 'debug' not in locals(): debug = {}
                debug['ocr_passport_no_candidates'] = potential_matches
            
            # 3. FastMRZ 成功但國籍是 CHN 時，中英文姓名仍用 OCR
            elif nationality == "CHN":
                exclude_names = ["中华", "人民", "共和国", "护照", "護照", "姓名", "性别", "出生", "签发", 
                                 "中國", "新疆", "公安部", "管理局", "四川", "移民", "河南", "廣東", "北京",
                                 "香港", "澳門", "特別", "行政"]
                chn_name_idx = -1
                for i, line in enumerate(lines):
                    clean_line = line.strip()
                    if re.match(r'^[\u4e00-\u9fa5·\.]{2,15}$', clean_line):
                        if not any(ex in clean_line for ex in exclude_names):
                            chn_name = clean_line
                            chn_name_idx = i
                            break
                
                if chn_name_idx >= 0:
                    for j in range(chn_name_idx + 1, min(chn_name_idx + 3, len(lines))):
                        next_line = lines[j].strip()
                        if re.match(r'^[A-Z]+[,\.]\s*[A-Z]+$', next_line):
                            eng_name_ocr = next_line.replace(",", " ").replace(".", " ").strip()
                            eng_name_ocr = " ".join(eng_name_ocr.split())
                            break
            
            # 組合結果
            data = {
                "passport_no": passport_no if fastmrz_success else (passport_no_ocr or passport_no),
                "eng_name": eng_name_ocr if eng_name_ocr else f"{surname} {given_name}".strip(),
                "nationality": nationality
            }
            if chn_name:
                data["chn_name"] = chn_name
            
            # Merge extra debug info
            debug_info = {
                "fastmrz_status": fastmrz_status,
                "parsed_surname": surname,
                "parsed_given_name": given_name
            }
            if 'debug' in locals():
                debug_info.update(debug)

            response_data = {
                "success": True,
                "doc_type": doc_type,
                "method": method,
                "data": data,
                "mrz_text": mrz_text,
                "debug": debug_info
            }
            save_log(tmp_path, response_data)
            
            # Clean up temp file
            os.unlink(tmp_path)
            
            return JSONResponse(response_data)
        


        # 4. 其他證件類型 (非國際護照)
        # Note: international_passport block returns above.
        # This part handles twn_id, twn_health, etc.
        
        data = parse_document(doc_type, full_text, lines)
        
        response_data = {
            "success": True,
            "doc_type": doc_type,
            "method": "ocr",
            "data": data,
            "raw_text": full_text
        }
        save_log(tmp_path, response_data)
        os.unlink(tmp_path)
        
        return JSONResponse(response_data)
        
    except Exception as e:
        return JSONResponse({"success": False, "error": str(e)})

# ==========================================
# 證件解析
# ==========================================
def extract_passport_no_from_mrz(lines):
    """從 MRZ 行提取護照號碼（通用）"""
    for line in lines:
        clean_line = line.strip().upper().replace('O', '0')
        
        # 排除常見的第一頁誤判
        if "ALLOW" in clean_line or "BEARER" in clean_line:
            continue
            
        # MRZ 第二行（不含 << 的長字串，通常是單一長串）
        # 嚴格限制：必須包含數字 (避免純英文句子被誤判)
        if re.match(r'^[A-Z0-9<]{30,}$', clean_line) and '<<' not in clean_line:
            # 必須包含數字，且不能全是英文
            if not any(c.isdigit() for c in clean_line):
                continue
                
            passport_no = clean_line[:9].replace('<', '')
            # 護照號碼通常 8-9 位，且應該符合常見格式
            if len(passport_no) >= 8 and re.match(r'^[A-Z0-9]+$', passport_no):
                return passport_no
    return None

def parse_document(doc_type, full_text, lines):
    """根據證件類型解析資料"""
    clean_text = re.sub(r'[\s\.\-\_]+', '', full_text).upper()
    
    if doc_type == "twn_id":
        return parse_twn_id(clean_text, lines)
    elif doc_type == "twn_health":
        return parse_twn_health(clean_text, lines)
    elif doc_type == "twn_passport":
        return parse_twn_passport(clean_text, lines)
    elif doc_type == "chn_passport":
        return parse_chn_passport(clean_text, lines)
    elif doc_type == "hk_passport":
        return parse_hk_passport(clean_text, lines)
    elif doc_type == "mo_passport":
        return parse_mo_passport(clean_text, lines)
    else:
        return {"raw_text": full_text}

def parse_twn_id(clean_text, lines):
    """解析台灣身分證"""
    data = {}
    
    # 身分證字號
    id_match = re.search(r'[A-Z][12]\d{8}', clean_text)
    if id_match:
        data["id_no"] = id_match.group(0)
    
    # 姓名（可能分成多行）
    for i, line in enumerate(lines):
        if "姓名" in line or "Name" in line:
            name_parts = []
            # 收集後續的中文姓名行
            for j in range(i + 1, min(i + 4, len(lines))):
                next_line = lines[j].strip()
                # 如果是純中文且長度合理，視為姓名的一部分
                if re.match(r'^[\u4e00-\u9fa5]{1,4}$', next_line):
                    # 排除關鍵字
                    if next_line not in ["出生", "年月日", "性別", "發證", "統一", "民國", "樣", "本"]:
                        name_parts.append(next_line)
                else:
                    break
            if name_parts:
                data["name"] = "".join(name_parts)
            break
    
    return data

def parse_twn_health(clean_text, lines):
    """解析台灣健保卡"""
    data = {}
    
    # 健保卡號（12位純數字，從原始行中找）
    for line in lines:
        clean_line = line.strip()
        # 健保卡號是 12 位純數字
        if re.match(r'^\d{12}$', clean_line):
            data["card_no"] = clean_line
            break
    
    # 姓名（2-4字中文，排除完整標題）
    for line in lines:
        clean_line = line.strip()
        if re.match(r'^[\u4e00-\u9fa5]{2,4}$', clean_line):
            # 只排除完整匹配的標題
            if clean_line not in ["全民健康", "健康保險", "全民健康保險"]:
                data["name"] = clean_line
                break
    
    # 身分證字號
    id_match = re.search(r'[A-Z]\d{9}', clean_text)
    if id_match:
        data["id_no"] = id_match.group(0)
    
    return data

def parse_twn_passport(clean_text, lines):
    """解析中華民國護照（台灣）"""
    data = {}
    
    # 1. 從 MRZ 提取英文姓名（MRZ 為主）
    for line in lines:
        clean_line = line.strip().upper()
        mrz_line = clean_line.replace(' ', '')
        if mrz_line.startswith('P') and '<<' in mrz_line and len(mrz_line) > 15:
            surname, given_name = parse_mrz_name(mrz_line)
            if surname:
                data["eng_name"] = f"{surname} {given_name}".strip()
            break
    
    # 2. MRZ 沒找到英文姓名，從 OCR 找
    if "eng_name" not in data:
        for line in lines:
            clean_line = line.strip()
            # 格式如 CHEN,MINGHUA 或 CHEN MING HUA
            if re.match(r'^[A-Z]+,\s*[A-Z\-]+$', clean_line):
                data["eng_name"] = clean_line.replace(",", " ").replace("-", " ").strip()
                break
            if re.match(r'^[A-Z][A-Z\s\-]{4,25}$', clean_line):
                exclude_eng = ["PASSPORT", "TAIWAN", "REPUBLIC", "SPECIMEN", "MINISTRY", 
                              "FOREIGN", "AFFAIRS", "TYPE", "CODE", "NAME", "DATE", "NATIONALITY"]
                if not any(ex in clean_line.upper() for ex in exclude_eng):
                    data["eng_name"] = clean_line.replace("-", " ").strip()
                    break
    
    # 護照號碼從 MRZ 提取
    passport_no = extract_passport_no_from_mrz(lines)
    if passport_no:
        data["passport_no"] = passport_no
    
    # MRZ 沒找到護照號碼，從 OCR 找（台灣護照號碼 9 位數字）
    if "passport_no" not in data:
        for line in lines:
            match = re.search(r'\b(\d{9})\b', line.strip())
            if match:
                data["passport_no"] = match.group(1)
                break
    
    # 3. 中文姓名（從 OCR）
    exclude_names = [
        "中華", "民國", "護照", "姓名", "性別", "出生", "日期", "效期", "簽發", "機關",
        "台灣", "外文", "別名", "身分", "國籍", "型式", "代碼"
    ]
    for line in lines:
        clean_line = line.strip()
        if re.match(r'^[\u4e00-\u9fa5]{2,4}$', clean_line):
            if not any(ex in clean_line for ex in exclude_names):
                data["chn_name"] = clean_line
                break
    
    return data

def parse_chn_passport(clean_text, lines, mrz_data=None):
    """解析中華人民共和國護照（中國大陸）"""
    data = {}
    
    # 0. 如果有 MRZ 數據（FastMRZ 成功），優先使用
    if mrz_data:
        if mrz_data.get("passport_no"):
            data["passport_no"] = mrz_data["passport_no"]
        if mrz_data.get("surname") or mrz_data.get("given_name"):
            surname = mrz_data.get("surname", "")
            given_name = mrz_data.get("given_name", "")
            data["eng_name"] = f"{surname} {given_name}".strip()
    
    # 1. 先取中文姓名（從 OCR），並記錄位置
    exclude_names = ["中华", "人民", "共和国", "护照", "護照", "姓名", "性别", "出生", "签发", 
                     "中國", "新疆", "公安部", "管理局", "四川", "移民", "河南", "廣東", "北京",
                     "協助", "需的", "便利", "通行的"]
    
    # 嘗試找到 "PASSPORT" 或 "护照" 標題行，避免讀到第一頁 (請求頁) 的雜訊
    # 標題通常很短 (如 "护照 PASSPORT")，而請求頁的內容通常是長句
    start_idx = 0
    for i, line in enumerate(lines):
        clean = line.strip().upper()
        if ("PASSPORT" in clean or "护照" in clean) and len(clean) < 20:
            start_idx = i
            break
            
    chn_name = ""
    chn_name_idx = -1
    for i in range(start_idx, len(lines)):
        line = lines[i]
        clean_line = line.strip()
        if re.match(r'^[\u4e00-\u9fa5·\.]{2,15}$', clean_line):
            if not any(ex in clean_line for ex in exclude_names):
                chn_name = clean_line
                chn_name_idx = i
                
                # 常見 OCR 誤判修正
                # 隽 (juàn) 常被誤認為 集 (jí)
                if "集" in chn_name and ("卢" in chn_name or "严" in chn_name): # 簡單上下文判斷，或直接替換
                     chn_name = chn_name.replace("集", "隽")
                
                data["chn_name"] = chn_name
                break
    
    # 2. 如果 MRZ 沒提供英文姓名，嘗試從 OCR 提取 (需小心避開 MRZ 行)
    if "eng_name" not in data:
        # A. 從 OCR 的 MRZ 行提取 (備用)
        for line in lines:
            clean_line = line.strip().upper()
            mrz_line = clean_line.replace(' ', '')
            if mrz_line.startswith('P') and '<<' in mrz_line and len(mrz_line) > 15:
                surname, given_name = parse_mrz_name(mrz_line)
                if surname:
                    data["eng_name"] = f"{surname} {given_name}".strip()
                break
                
        # B. 從視覺讀取區 (Visual Inspection Zone) 提取
        # 優先檢查中文姓名下一行
        if chn_name_idx >= 0:
            for j in range(chn_name_idx + 1, min(chn_name_idx + 3, len(lines))):
                next_line = lines[j].strip()
                # 排除含有 << 的行 (避免抓到 MRZ)
                if "<<" in next_line:
                    continue
                    
                # 格式如 LU.JUNYAN 或 ZHANG,WEIYING
                # 修改正則：允許逗號、點或空白分隔
                if re.match(r'^[A-Z\s]+[,\.][\s]*[A-Z\s]+$', next_line):
                    clean_eng = next_line.replace(",", " ").replace(".", " ").strip()
                    data["eng_name"] = " ".join(clean_eng.split())
                    break
    
    # 3. 護照號碼
    if "passport_no" not in data:
        # A. 嘗試從 OCR 的 MRZ 行提取
        passport_no = extract_passport_no_from_mrz(lines)
        if passport_no:
            data["passport_no"] = passport_no
            
        # B. 從 OCR 內容提取 (視覺區)
        else:
            for i in range(start_idx, len(lines)): # 只搜尋標題之後
                line = lines[i]
                # 排除常見誤判字詞
                if "ALLOW" in line.upper() or "BEARER" in line.upper():
                    continue
                    
                match = re.search(r'\b([EGDSPWHL]\d{8})\b', line.strip().upper())
                if match:
                    data["passport_no"] = match.group(1)
                    break
    
    return data

def parse_hk_passport(clean_text, lines, mrz_data=None):
    """解析香港特別行政區護照"""
    data = {}
    
    # 0. MRZ 優先
    if mrz_data:
        if mrz_data.get("passport_no"):
            data["passport_no"] = mrz_data["passport_no"]
        if mrz_data.get("surname") or mrz_data.get("given_name"):
            surname = mrz_data.get("surname", "")
            given_name = mrz_data.get("given_name", "")
            data["eng_name"] = f"{surname} {given_name}".strip()
            
    # 1. 嘗試找到 "PASSPORT" 或 "HONG KONG" 標題行，避免讀到備註頁
    start_idx = 0
    for i, line in enumerate(lines):
        clean = line.strip().upper()
        # 香港護照通常有 "HONG KONG SPECIAL ADMINISTRATIVE REGION"
        # Document of Identity 也有 HONG KONG
        if ("PASSPORT" in clean or "HONG KONG" in clean or "IDENTITY" in clean) and len(clean) < 50:
            start_idx = i
            break

    # 2. 從 MRZ 提取英文姓名（MRZ 為主）
    # (保留此邏輯作為 OCR 的備援，若 FastMRZ 失敗)
    if "eng_name" not in data:
        for line in lines:
            clean_line = line.strip().upper()
            mrz_line = clean_line.replace(' ', '')
            # MRZ 可能以 P (Passport), V (Visa), D (Doc Type), I (ID) 開頭
            if mrz_line and mrz_line[0] in ['P', 'V', 'D', 'I'] and '<<' in mrz_line and len(mrz_line) > 15:
                surname, given_name = parse_mrz_name(mrz_line)
                if surname:
                    data["eng_name"] = f"{surname} {given_name}".strip()
                break
    
    # 護照號碼從 MRZ 提取 (OCR 備援)
    if "passport_no" not in data:
        passport_no = extract_passport_no_from_mrz(lines)
        if passport_no:
            data["passport_no"] = passport_no
    
    # 3. 中文姓名和英文姓名備援（從 OCR 的 "中文/英文" 格式）
    surname_chn = ""
    given_chn = ""
    surname_eng = ""
    given_eng = ""
    
    exclude_chn = ["姓", "名", "香港", "特別", "行政", "護照", "姓名", "性別", "出生", "簽發", "籤發", 
                   "機關", "備注", "備註", "儒注", "樣本", "國籍", "日期", "入境", "事務", "頻別", "籤國", "籤登",
                   "代碼", "類別", "有效", "期至", "地點", "圖籍", "經件", "SERVER", "VAT", "OBSERVATIONS"]
    
    exclude_eng = ["NATIONALITY", "SEX", "BIRTH", "PLACE", "ISSUING", "AUTHORITY", "DATE", "OF", "CODE", "TYPE", "SPECIMEN"]

    for i in range(start_idx, len(lines)): # 只搜尋標題之後
        line = lines[i]
        clean_line = line.strip()
        
        # 修正 Regex: 允許英文姓名包含空白 (e.g. LOK YAU)
        # 格式: 中文(1-3字) / 英文(2-30字,含空白)
        match = re.match(r'^([\u4e00-\u9fa5]{1,4})\s*/\s*([A-Z\s]{2,40})$', clean_line)
        if match:
            chn_part = match.group(1).strip()
            eng_part = match.group(2).strip()
            
            # 過濾中文雜訊
            if any(ex in chn_part for ex in exclude_chn):
                continue
            
            # 過濾英文雜訊 (如果包含關鍵字如 NATIONALITY，則截斷)
            for ex in exclude_eng:
                if ex in eng_part:
                    eng_part = eng_part.split(ex)[0].strip()
            
            # Double check extracted English length
            if len(eng_part) < 2: 
                continue

            # 填入姓
            if not surname_chn:
                surname_chn = chn_part
                surname_eng = eng_part
            # 填入名
            elif not given_chn:
                given_chn = chn_part
                given_eng = eng_part
    
    if surname_chn or given_chn:
        data["chn_name"] = surname_chn + given_chn
    
    # MRZ 沒找到英文姓名時，從 OCR 備援
    if "eng_name" not in data and (surname_eng or given_eng):
        data["eng_name"] = (surname_eng + " " + given_eng).strip()
    
    # MRZ 沒找到護照號碼，從 OCR 找
    # 香港護照號碼 H/K/E/S/P/D... + 8位數字 或 L + 数字
    # 現代護照也可能 2字母開頭 (e.g. HJ) 或 Doc Identity (D開頭 + 8數字)
    # Regex: [A-Z]{1,2} 接著 7-8 位數字
    if "passport_no" not in data:
        for i in range(start_idx, len(lines)):
            line = lines[i]
            # 排除 ALLOW/BEARER 等
            if "ALLOW" in line.upper() or "BEARER" in line.upper():
                continue
                
            match = re.search(r'\b([A-Z]{1,2}\d{7,8})\b', line.strip().upper())
            if match:
                # 簡單驗證：至少含一個英文字母
                cand = match.group(1)
                # 對於 8 碼全是數字的情況 (少見，但如果有 H + 8數字，H 是字母)
                # 確保開頭是字母
                if cand[0].isalpha():
                    data["passport_no"] = cand
                    break
    
    return data

def parse_mo_passport(clean_text, lines, mrz_data=None):
    """解析澳門特別行政區護照"""
    data = {}
    
    # 0. MRZ 優先
    if mrz_data:
        if mrz_data.get("passport_no"):
            data["passport_no"] = mrz_data["passport_no"]
        if mrz_data.get("surname") or mrz_data.get("given_name"):
            surname = mrz_data.get("surname", "")
            given_name = mrz_data.get("given_name", "")
            data["eng_name"] = f"{surname} {given_name}".strip()
            
    # 1. 嘗試找到 "MACAU" / "PASSPORT" / "REPUBLIC" 標題行，避免讀到備註頁
    start_idx = 0
    for i, line in enumerate(lines):
        clean = line.strip().upper()
        if ("PASSPORT" in clean or "MACAO" in clean or "MACAU" in clean) and len(clean) < 40:
            start_idx = i
            break

    # 如果沒 MRZ，嘗試從 OCR 提取英文名
    if "eng_name" not in data:
        # 尋找全大寫英文名
        for i in range(start_idx, len(lines)):
            line = lines[i]
            upper_line = re.sub(r'[^A-Z\s]', '', line.upper()).strip()
             # 排除包含數字或特殊符號的行
            if len(upper_line) > 3:
                 exclude_words = ["MACAO", "CHINA", "PASSPORT", "SEX", "DATE", "BIRTH", "PLACE", "ISSUING", "GIVEN", "AUTHORITY", "ID", "NO", "CODE", "TYPE", "SURNAME", "NAME", "REPUBLIC", "SPECIAL", "ADMINISTRATIVE", "REGION", "SPECIMEN"]
                 # 檢查是否整行都是排除字
                 if not any(ex in upper_line for ex in exclude_words):
                     # 簡單驗證：至少有兩個單字 (First Last) 或 長度夠長
                     if " " in upper_line or len(upper_line) > 5:
                         data["eng_name"] = upper_line
                         break

    # 4. MRZ 沒找到護照號碼，從 OCR 找
    # 澳門護照號碼通常是 M + 7位數字
    if "passport_no" not in data:
        for i in range(start_idx, len(lines)):
            line = lines[i]
            if "ALLOW" in line.upper() or "BEARER" in line.upper(): continue
            
            # 修正: 支援 M開頭 或 MA開頭 或 樣本 (MB, ME...)
            # 放寬為 1-2 字母 + 7-8 數字
            match = re.search(r'\b([A-Z]{1,2}\d{7,8})\b', line.strip().upper())
            if match:
                 # 簡單驗證：至少含一個英文字母
                cand = match.group(1)
                if cand[0].isalpha():
                    data["passport_no"] = cand
                    break
                
    return data

# ==========================================
# 健康檢查
# ==========================================
if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=58998)
