import { useState } from 'react'
import './App.css'
import OCRUploader from './components/OCRUploader'

function App() {
    return (
        <div className="app-container">
            <header className="app-header">
                <h1>OCR2 Workspace</h1>
                <p className="subtitle">React + FastAPI OCR Service</p>
            </header>

            <main>
                <OCRUploader />
            </main>

        </div>
    )
}

export default App
