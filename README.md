# OCR2 Workspace

這是一個整合 React 前端與 Python FastAPI 後端的 OCR 辨識專案。

## 系統架構

- **Frontend**: React + Vite
- **Backend**: Python FastAPI + RapidOCR + FastMRZ

## 最新功能 (v1.1)

- **港澳證件支援**：
  - 支援 **香港特區護照** (H/K/E/S/P...), **簽證身份書** (D開頭)
  - 支援 **澳門特區護照** (M/MA/MB...)
  - 自動偵測並智慧路由 "HONG KONG", "MACAO", "IDENTITY" 等關鍵字
  - 優化姓名與護照號碼擷取規則，排除雜訊 (如 SPECIMEN)

## 快速開始

1. **安裝依賴** (如果您還沒安裝)
   
   前端 (請在專案根目錄執行):
   ```bash
   npm install
   ```

   後端 (將由啟動腳本自動處理，或手動安裝):
   ```bash
   pip install -r backend/requirements.txt
   ```

2. **啟動說明**

   我已為您準備了懶人包腳本：

   - **雙擊 `run_all.bat`**: 會同時開啟兩個視窗，分別執行後端伺服器與前端網頁。

   或者分開執行：
   - 後端: 執行 `run_server.bat` (Port: 58998)
   - 前端: 執行 `npm run dev` (Port: 5173)

## 功能使用

1. 打開瀏覽器訪問前端頁面 (預設 http://localhost:5173)。
2. 點擊「選擇圖片」上傳護照或身分證圖片。
3. 點擊「開始辨識」。
4. 系統會自動判斷證件類型並回傳辨識結果。

## 開發筆記

- 後端 `server.py` 已加入 CORS 設定，允許前端跨域存取。
- 若遇到 `npm` 無法執行，請檢查 Node.js 環境變數。

