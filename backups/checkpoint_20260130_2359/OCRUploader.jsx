import { useState, useEffect } from 'react';
import './OCRUploader.css';

const OCRUploader = () => {
    const [file, setFile] = useState(null);
    const [loading, setLoading] = useState(false);
    const [result, setResult] = useState(null);
    const [error, setError] = useState(null);
    const [preview, setPreview] = useState(null);
    const [history, setHistory] = useState([]);

    // 載入歷史紀錄
    const fetchHistory = async () => {
        try {
            const res = await fetch('http://localhost:58998/logs');
            if (res.ok) {
                const data = await res.json();
                setHistory(data);
            }
        } catch (e) {
            console.error("Failed to fetch history", e);
        }
    };

    // 初始載入
    useEffect(() => {
        fetchHistory();
    }, []);

    const handleFileChange = (e) => {
        const selectedFile = e.target.files[0];
        if (selectedFile) {
            setFile(selectedFile);
            setResult(null);
            setError(null);

            // Create preview URL
            const objectUrl = URL.createObjectURL(selectedFile);
            setPreview(objectUrl);
        }
    };

    const handleUpload = async () => {
        if (!file) return;

        setLoading(true);
        setError(null);

        const formData = new FormData();
        formData.append('file', file);

        try {
            // 假設後端跑在 58998 port
            const response = await fetch('http://localhost:58998/auto', {
                method: 'POST',
                body: formData,
            });

            if (!response.ok) {
                throw new Error(`Upload failed: ${response.statusText} `);
            }

            const data = await response.json();
            setResult(data);
            // 重新載入歷史紀錄
            fetchHistory();
        } catch (err) {
            console.error(err);
            setError(err.message || '發生錯誤');
        } finally {
            setLoading(false);
        }
    };

    return (
        <div className="ocr-container">
            <div className="main-panel">
                <div className="upload-section">
                    <h2>證件 OCR 辨識</h2>
                    <input
                        type="file"
                        accept="image/*"
                        onChange={handleFileChange}
                        id="file-input"
                        className="file-input"
                    />
                    <label htmlFor="file-input" className="file-label">
                        {file ? file.name : '選擇圖片'}
                    </label>

                    {preview && (
                        <div className="preview-container">
                            <img src={preview} alt="Preview" className="image-preview" />
                        </div>
                    )}

                    <button
                        onClick={handleUpload}
                        disabled={!file || loading}
                        className="upload-button"
                    >
                        {loading ? '辨識中...' : '開始辨識'}
                    </button>
                </div>

                {error && <div className="error-message">{error}</div>}

                {result && (
                    <div className="result-section">
                        <h3>本次辨識結果</h3>
                        <div className="result-card">
                            <div className="result-item">
                                <span className="label">證件類型:</span>
                                <span className="value">{getDocTypeName(result.doc_type)}</span>
                            </div>

                            {result.success ? (
                                <div className="extracted-data">
                                    <h4>提取資料:</h4>
                                    <pre>{JSON.stringify(result.data, null, 2)}</pre>
                                </div>
                            ) : (
                                <div className="error-message">辨識失敗: {result.error}</div>
                            )}

                            {result.debug && (
                                <details className="debug-info">
                                    <summary>除錯資訊</summary>
                                    <pre>{JSON.stringify(result.debug, null, 2)}</pre>
                                </details>
                            )}
                        </div>
                    </div>
                )}
            </div>

            <div className="history-panel">
                <h3>歷史紀錄 (最近 50 筆)</h3>
                <div className="history-list">
                    {history.map((log) => (
                        <div key={log.timestamp} className="history-item" onClick={() => setResult(log.data)}>
                            <div className="history-img">
                                <img src={`http://localhost:58998/log_images/${log.timestamp}_${log.filename.replace('.json', '.jpg')}`}
                                    alt="log"
                                    onError={(e) => {
                                        e.target.src = `http://localhost:58998/log_images/${log.timestamp}_${log.filename.replace('.json', '')}`; // Try without extension replacement
                                    }} />
                            </div >
                            <div className="history-info">
                                <div>{log.data.doc_type || 'Unknown'}</div>
                                <div className="history-time">{formatTime(log.timestamp)}</div>
                            </div>
                        </div >
                    ))}
                </div >
            </div >
        </div >
    );
};

const formatTime = (ts) => {
    // timestamp format: YYYYMMDD_HHMMSS
    if (!ts) return '';
    const date = ts.split('_')[0];
    const time = ts.split('_')[1];
    return `${date.substr(4, 2)}/${date.substr(6, 2)} ${time.substr(0, 2)}:${time.substr(2, 2)}`;
}

const getDocTypeName = (type) => {
    const map = {
        'twn_id': '台灣身分證',
        'twn_health': '健保卡',
        'twn_passport': '台灣護照',
        'chn_passport': '中國護照',
        'hk_passport': '香港護照',
        'mo_passport': '澳門護照',
        'international_passport': '國際護照',
        'unknown': '未知類型'
    };
    return map[type] || type;
};

export default OCRUploader;
