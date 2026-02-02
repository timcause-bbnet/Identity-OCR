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
    if "PASSPORT" in text_upper or "P<" in text:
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
            
            # 國籍是 CHN 時，轉為 chn_passport 處理
            if nationality == "CHN":
                os.unlink(tmp_path)
                doc_type = "chn_passport"
                data = parse_chn_passport(re.sub(r'[\s\.\-\_]+', '', full_text).upper(), lines)
                return JSONResponse({
                    "success": True,
                    "doc_type": doc_type,
                    "method": "ocr",
                    "data": data,
                    "raw_text": full_text
                })
            
            os.unlink(tmp_path)
            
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
                for line in lines:
                    # 嘗試匹配常見格式
                    match = re.search(r'\b([A-Z]{1,2}\d{7,8})\b', line.strip().upper())
                    if match:
                        passport_no_ocr = match.group(1)
                        break
            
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
            
            return JSONResponse({
                "success": True,
                "doc_type": doc_type,
                "method": method,
                "data": data,
                "mrz_text": mrz_text,
                "debug": {
                    "fastmrz_status": fastmrz_status,
                    "parsed_surname": surname,
                    "parsed_given_name": given_name
                }
            })
        
        os.unlink(tmp_path)
        
        # 其他證件使用 OCR
        data = parse_document(doc_type, full_text, lines)
        
        return JSONResponse({
            "success": True,
            "doc_type": doc_type,
            "method": "ocr",
            "data": data,
            "raw_text": full_text
        })
        
    except Exception as e:
        return JSONResponse({"success": False, "error": str(e)})

# ==========================================
# 證件解析
# ==========================================
def extract_passport_no_from_mrz(lines):
    """從 MRZ 行提取護照號碼（通用）"""
    for line in lines:
        clean_line = line.strip().upper().replace('O', '0')
        # MRZ 第二行（不含 << 的長字串）
        if re.match(r'^[A-Z0-9<]{30,}$', clean_line) and '<<' not in clean_line:
            passport_no = clean_line[:9].replace('<', '')
            # 護照號碼通常 8-9 位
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

def parse_chn_passport(clean_text, lines):
    """解析中華人民共和國護照（中國大陸）"""
    data = {}
    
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
                data["chn_name"] = chn_name
                break
    
    # 2. 從 MRZ 提取英文姓名（MRZ 為主）
    for line in lines:
        clean_line = line.strip().upper()
        mrz_line = clean_line.replace(' ', '')
        if mrz_line.startswith('P') and '<<' in mrz_line and len(mrz_line) > 15:
            surname, given_name = parse_mrz_name(mrz_line)
            if surname:
                data["eng_name"] = f"{surname} {given_name}".strip()
            break
    
    # 3. 如果 MRZ 沒找到英文姓名，從中文姓名下一行找
    if "eng_name" not in data and chn_name_idx >= 0:
        # 優先檢查中文姓名下一行
        for j in range(chn_name_idx + 1, min(chn_name_idx + 3, len(lines))):
            next_line = lines[j].strip()
            # 格式如 LU.JUNYAN 或 ZHANG,WEIYING
            if re.match(r'^[A-Z]+[,\.][A-Z]+$', next_line):
                data["eng_name"] = next_line.replace(",", " ").replace(".", " ").strip()
                break
    
    # 4. 還沒找到，從全部 OCR 找
    if "eng_name" not in data:
        for line in lines:
            clean_line = line.strip()
            # 格式如 LU.JUNYAN 或 ZHANG,WEIYING
            if re.match(r'^[A-Z]+[,\.][A-Z]+$', clean_line):
                data["eng_name"] = clean_line.replace(",", " ").replace(".", " ").strip()
                break
    
    # 護照號碼從 MRZ 提取
    passport_no = extract_passport_no_from_mrz(lines)
    if passport_no:
        data["passport_no"] = passport_no
    
    # 如果 MRZ 沒找到護照號碼，從 OCR 找
    if "passport_no" not in data:
        for line in lines:
            match = re.search(r'\b([EGDSPWHL]\d{8})\b', line.strip().upper())
            if match:
                data["passport_no"] = match.group(1)
                break
    
    return data

def parse_hk_passport(clean_text, lines):
    """解析香港特別行政區護照"""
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
    
    # 護照號碼從 MRZ 提取
    passport_no = extract_passport_no_from_mrz(lines)
    if passport_no:
        data["passport_no"] = passport_no
    
    # 2. 中文姓名和英文姓名備援（從 OCR 的 "中文/英文" 格式）
    surname_chn = ""
    given_chn = ""
    surname_eng = ""
    given_eng = ""
    
    exclude_chn = ["姓", "名", "香港", "特別", "行政", "護照", "姓名", "性別", "出生", "簽發", "籤發", 
                   "機關", "備注", "樣本", "國籍", "日期", "入境", "事務", "頻別", "籤國", "籤登",
                   "代碼", "類別", "有效", "期至", "地點", "圖籍", "經件"]
    
    for line in lines:
        clean_line = line.strip()
        match = re.match(r'^([\u4e00-\u9fa5]{1,3})/([A-Z]{2,15})$', clean_line)
        if match:
            chn_part = match.group(1)
            eng_part = match.group(2)
            if any(ex in chn_part for ex in exclude_chn):
                continue
            if not surname_chn and re.match(r'^[\u4e00-\u9fa5]{1,4}$', surname_chn):
                surname_chn = chn_part
                surname_eng = eng_part
            elif not given_chn:
                given_chn = chn_part
                given_eng = eng_part
    
    if surname_chn or given_chn:
        data["chn_name"] = surname_chn + given_chn
    
    # MRZ 沒找到英文姓名時，從 OCR 備援
    if "eng_name" not in data and (surname_eng or given_eng):
        data["eng_name"] = (surname_eng + " " + given_eng).strip()
    
    # MRZ 沒找到護照號碼，從 OCR 找（香港護照號碼 H/K 開頭 + 8位）
    if "passport_no" not in data:
        for line in lines:
            match = re.search(r'\b([HK]\d{8})\b', line.strip().upper())
            if match:
                data["passport_no"] = match.group(1)
                break
    
    return data

def parse_mo_passport(clean_text, lines):
    """解析澳門特別行政區護照"""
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
    
    # 護照號碼從 MRZ 提取
    passport_no = extract_passport_no_from_mrz(lines)
    if passport_no:
        data["passport_no"] = passport_no
    
    # 2. 中文姓名和英文姓名備援（從 OCR）
    surname_chn = ""
    given_chn = ""
    surname_eng = ""
    given_eng = ""
    
    exclude_chn = ["澳門", "特別", "行政", "護照", "姓名", "性別", "出生", "簽發", "機關", 
                   "樣本", "國籍", "日期", "有效", "中華", "人民", "共和"]
    
    for i, line in enumerate(lines):
        clean_line = line.strip()
        
        # 姓/SURNAME 標記後
        if "姓/" in clean_line or "/SURNAME" in clean_line:
            for j in range(i + 1, min(i + 3, len(lines))):
                next_line = lines[j].strip()
                if not surname_chn and re.match(r'^[\u4e00-\u9fa5]{1,2}$', next_line):
                    if not any(ex in next_line for ex in exclude_chn):
                        surname_chn = next_line
                if not surname_eng and re.match(r'^[A-Z]{2,10}$', next_line):
                    surname_eng = next_line
        
        # 名/GIVEN 標記後
        if "名/" in clean_line or "/GIVEN" in clean_line:
            for j in range(i + 1, min(i + 3, len(lines))):
                next_line = lines[j].strip()
                if not given_chn and re.match(r'^[\u4e00-\u9fa5]{1,3}$', next_line):
                    if not any(ex in next_line for ex in exclude_chn):
                        given_chn = next_line
                if not given_eng and re.match(r'^[A-Z][A-Z\s]{1,15}$', next_line):
                    given_eng = next_line
    
    if surname_chn or given_chn:
        data["chn_name"] = surname_chn + given_chn
    
    # MRZ 沒找到英文姓名時，從 OCR 備援
    if "eng_name" not in data and (surname_eng or given_eng):
        data["eng_name"] = (surname_eng + " " + given_eng).strip()
    
    # MRZ 沒找到護照號碼，從 OCR 找（澳門護照號碼 MA 開頭 + 7位）
    if "passport_no" not in data:
        for line in lines:
            match = re.search(r'\b(MA\d{7})\b', line.strip().upper())
            if match:
                data["passport_no"] = match.group(1)
                break
    
    return data

# ==========================================
# 健康檢查
# ==========================================
if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=58998)
