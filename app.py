import os
from pathlib import Path
from flask import Flask, render_template, request, jsonify, send_file
from werkzeug.utils import secure_filename
from config import Config
from models.database import (
    init_db, save_screening, get_history, get_screening_by_id,
    delete_screening, clear_all_history
)
from services.parser import DocumentParser
from services.screener_engine import ScreenerEngine
from services.gemini_screener import GeminiScreener

app = Flask(__name__, template_folder="templates", static_folder="static")
app.config.from_object(Config)

# Initialize database
init_db()

ALLOWED_EXTENSIONS = {"pdf", "docx", "doc", "txt", "md"}

def allowed_file(filename: str) -> bool:
    return "." in filename and filename.rsplit(".", 1)[1].lower() in ALLOWED_EXTENSIONS

@app.route("/")
def index():
    return render_template("index.html")

@app.route("/api/status", methods=["GET"])
def get_status():
    has_gemini = GeminiScreener.is_configured()
    return jsonify({
        "status": "online",
        "gemini_configured": has_gemini,
        "gemini_model": Config.GEMINI_MODEL,
        "local_nlp_ready": True,
        "supported_formats": [".pdf", ".docx", ".txt"]
    })

@app.route("/api/save-api-key", methods=["POST"])
def save_api_key():
    data = request.get_json() or {}
    key = data.get("api_key", "").strip()
    if not key:
        return jsonify({"success": False, "error": "API Key cannot be empty."}), 400

    # Save to environment and Config in-memory
    os.environ["GEMINI_API_KEY"] = key
    Config.GEMINI_API_KEY = key

    # Also persist to .env file if it exists
    env_path = Config.BASE_DIR / ".env"
    try:
        if env_path.exists():
            content = env_path.read_text(encoding="utf-8")
            if "GEMINI_API_KEY=" in content:
                import re
                content = re.sub(r"GEMINI_API_KEY=.*", f"GEMINI_API_KEY={key}", content)
            else:
                content += f"\nGEMINI_API_KEY={key}\n"
            env_path.write_text(content, encoding="utf-8")
    except Exception:
        pass

    return jsonify({"success": True, "message": "Gemini API key updated successfully."})

@app.route("/api/presets", methods=["GET"])
def get_presets():
    resumes_dir = Config.BASE_DIR / "sample_data" / "resumes"
    jd_dir = Config.BASE_DIR / "sample_data" / "job_descriptions"

    resumes = []
    if resumes_dir.exists():
        for f in resumes_dir.glob("*.txt"):
            resumes.append({
                "id": f.stem,
                "title": f.stem.replace("_", " ").title(),
                "content": f.read_text(encoding="utf-8")
            })

    job_descriptions = []
    if jd_dir.exists():
        for f in jd_dir.glob("*.txt"):
            first_line = ""
            try:
                content = f.read_text(encoding="utf-8")
                first_line = content.splitlines()[0].replace("JOB TITLE:", "").strip()
            except Exception:
                pass
            job_descriptions.append({
                "id": f.stem,
                "title": first_line or f.stem.replace("_", " ").title(),
                "content": content
            })

    return jsonify({
        "sample_resumes": resumes,
        "sample_job_descriptions": job_descriptions
    })

@app.route("/api/screen", methods=["POST"])
def screen_single():
    try:
        job_text = request.form.get("job_text", "").strip()
        job_title = request.form.get("job_title", "Software Engineering Position").strip()
        engine_mode = request.form.get("engine_mode", "auto").strip()
        custom_key = request.form.get("api_key", "").strip() or None

        if not job_text:
            return jsonify({"error": "Job description is required."}), 400

        resume_text = ""
        filename = "pasted_resume.txt"

        if "resume_file" in request.files:
            file = request.files["resume_file"]
            if file and file.filename:
                if not allowed_file(file.filename):
                    return jsonify({"error": f"File type not allowed. Supported formats: {', '.join(ALLOWED_EXTENSIONS)}"}), 400
                filename = secure_filename(file.filename)
                save_path = Config.UPLOAD_FOLDER / filename
                file.save(str(save_path))
                resume_text = DocumentParser.extract_text(str(save_path))
        elif request.form.get("resume_text"):
            resume_text = request.form.get("resume_text", "").strip()
            filename = request.form.get("resume_name", "Raw Text Resume")
        else:
            return jsonify({"error": "No resume file or text provided."}), 400

        if not resume_text.strip():
            return jsonify({"error": "Extracted resume content is empty. Please verify file content."}), 400

        cand_info = DocumentParser.extract_candidate_info(resume_text, filename)
        result = ScreenerEngine.screen_resume(
            resume_text=resume_text,
            job_text=job_text,
            engine_mode=engine_mode,
            candidate_info=cand_info,
            api_key=custom_key
        )
        result["filename"] = filename
        result["job_title"] = job_title

        # Persist to database
        record_id = save_screening(
            candidate_name=result.get("candidate_name", "Candidate"),
            job_title=job_title,
            overall_score=result.get("overall_score", 0),
            verdict=result.get("verdict", "N/A"),
            engine_used=result.get("engine", "Unknown"),
            filename=filename,
            result_data=result
        )
        result["id"] = record_id

        return jsonify({"success": True, "data": result})

    except Exception as e:
        return jsonify({"error": str(e)}), 500

@app.route("/api/screen-batch", methods=["POST"])
def screen_batch():
    try:
        job_text = request.form.get("job_text", "").strip()
        job_title = request.form.get("job_title", "Software Engineering Position").strip()
        engine_mode = request.form.get("engine_mode", "auto").strip()
        custom_key = request.form.get("api_key", "").strip() or None

        if not job_text:
            return jsonify({"error": "Job description is required."}), 400

        files = request.files.getlist("resume_files")
        if not files or len(files) == 0:
            return jsonify({"error": "No resume files uploaded for batch screening."}), 400

        resumes = []
        for file in files:
            if file and file.filename and allowed_file(file.filename):
                fname = secure_filename(file.filename)
                save_path = Config.UPLOAD_FOLDER / fname
                file.save(str(save_path))
                text = DocumentParser.extract_text(str(save_path))
                cand_info = DocumentParser.extract_candidate_info(text, fname)
                resumes.append({
                    "text": text,
                    "filename": fname,
                    "candidate_info": cand_info
                })

        if not resumes:
            return jsonify({"error": "None of the uploaded files could be parsed."}), 400

        batch_results = ScreenerEngine.screen_batch(
            resumes=resumes,
            job_text=job_text,
            engine_mode=engine_mode,
            api_key=custom_key
        )

        # Save all results to DB
        for item in batch_results:
            if "overall_score" in item:
                rec_id = save_screening(
                    candidate_name=item.get("candidate_name", "Candidate"),
                    job_title=job_title,
                    overall_score=item.get("overall_score", 0),
                    verdict=item.get("verdict", "N/A"),
                    engine_used=item.get("engine", "Unknown"),
                    filename=item.get("filename", ""),
                    result_data=item
                )
                item["id"] = rec_id

        return jsonify({
            "success": True,
            "total_processed": len(batch_results),
            "job_title": job_title,
            "data": batch_results
        })

    except Exception as e:
        return jsonify({"error": str(e)}), 500

@app.route("/api/history", methods=["GET"])
def history_list():
    records = get_history(limit=50)
    return jsonify({"success": True, "records": records})

@app.route("/api/history/<int:record_id>", methods=["GET"])
def history_detail(record_id):
    rec = get_screening_by_id(record_id)
    if not rec:
        return jsonify({"error": "Record not found"}), 404
    return jsonify({"success": True, "record": rec})

@app.route("/api/history/<int:record_id>", methods=["DELETE"])
def history_delete(record_id):
    success = delete_screening(record_id)
    return jsonify({"success": success})

@app.route("/api/history/clear", methods=["POST"])
def history_clear():
    clear_all_history()
    return jsonify({"success": True, "message": "History cleared."})

@app.route("/api/copilot/chat", methods=["POST"])
def copilot_chat():
    data = request.get_json() or {}
    message = data.get("message", "").strip()
    resume_text = data.get("resume_text", "")
    job_text = data.get("job_text", "")
    candidate_data = data.get("candidate_data", {})
    history = data.get("history", [])
    custom_key = data.get("api_key") or None

    if not message:
        return jsonify({"error": "Message cannot be empty."}), 400

    from services.copilot_service import RecruiterCopilot
    try:
        reply = RecruiterCopilot.ask(
            message=message,
            resume_text=resume_text,
            job_text=job_text,
            candidate_data=candidate_data,
            history=history,
            api_key=custom_key
        )
        return jsonify({"success": True, "data": reply})
    except Exception as e:
        return jsonify({"error": str(e)}), 500

@app.route("/report/<int:record_id>")
def view_report(record_id):
    rec = get_screening_by_id(record_id)
    if not rec:
        return "Report not found", 404
    return render_template("report.html", record=rec, data=rec["result_data"])

if __name__ == "__main__":
    print(f"[AI Resume Screener] Server starting on http://{Config.HOST}:{Config.PORT}")
    app.run(host=Config.HOST, port=Config.PORT, debug=Config.DEBUG)



