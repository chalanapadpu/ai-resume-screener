import sys
import os
from pathlib import Path
from services.parser import DocumentParser
from services.screener_engine import ScreenerEngine
from config import Config

def print_banner():
    print("=" * 60)
    print("         AI RESUME SCREENER - INTERACTIVE CLI          ")
    print("=" * 60)

def prompt_multiline(prompt_text):
    print(f"\n{prompt_text}")
    print("(Paste text below. Type 'END' on a new line and press Enter to finish):")
    lines = []
    while True:
        try:
            line = input()
            if line.strip() == "END":
                break
            lines.append(line)
        except EOFError:
            break
    return "\n".join(lines).strip()

def run_interactive_screener():
    print_banner()

    # 1. Job Title
    job_title = input("\n[1/4] Enter Target Job Title (e.g. Senior Python Engineer): ").strip()
    if not job_title:
        job_title = "Senior Software Engineer"

    # 2. Job Description
    print("\n[2/4] Choose Job Description Source:")
    print("  1. Choose from sample preset")
    print("  2. Provide a file path (.pdf, .docx, .txt)")
    print("  3. Paste job description text")
    jd_choice = input("Enter choice (1, 2, or 3) [Default: 1]: ").strip() or "1"

    job_text = ""
    if jd_choice == "1":
        presets_dir = Path("sample_data/job_descriptions")
        jds = list(presets_dir.glob("*.txt"))
        for i, jd in enumerate(jds, 1):
            print(f"    {i}. {jd.stem.replace('_', ' ').title()}")
        selected = input(f"Choose preset (1-{len(jds)}) [Default: 1]: ").strip() or "1"
        try:
            idx = int(selected) - 1
            job_text = DocumentParser.extract_text(str(jds[idx]))
            print(f"Loaded: {jds[idx].name}")
        except Exception:
            job_text = DocumentParser.extract_text(str(jds[0]))
    elif jd_choice == "2":
        path = input("Enter path to Job Description file: ").strip()
        job_text = DocumentParser.extract_text(path)
    else:
        job_text = prompt_multiline("Paste the Job Description:")

    if not job_text:
        print("[!] Error: Job description cannot be empty.")
        return

    # 3. Resume
    print("\n[3/4] Choose Resume Source:")
    print("  1. Choose from sample candidate resume")
    print("  2. Provide a file path (.pdf, .docx, .txt)")
    print("  3. Paste resume text")
    res_choice = input("Enter choice (1, 2, or 3) [Default: 1]: ").strip() or "1"

    resume_text = ""
    filename = "input_resume.txt"
    if res_choice == "1":
        resumes_dir = Path("sample_data/resumes")
        resumes = list(resumes_dir.glob("*.txt"))
        for i, r in enumerate(resumes, 1):
            print(f"    {i}. {r.stem.replace('_', ' ').title()}")
        selected = input(f"Choose sample (1-{len(resumes)}) [Default: 1]: ").strip() or "1"
        try:
            idx = int(selected) - 1
            filename = resumes[idx].name
            resume_text = DocumentParser.extract_text(str(resumes[idx]))
            print(f"Loaded: {resumes[idx].name}")
        except Exception:
            filename = resumes[0].name
            resume_text = DocumentParser.extract_text(str(resumes[0]))
    elif res_choice == "2":
        path = input("Enter path to Resume file (.pdf, .docx, .txt): ").strip()
        filename = Path(path).name
        resume_text = DocumentParser.extract_text(path)
    else:
        resume_text = prompt_multiline("Paste the Candidate's Resume:")

    if not resume_text:
        print("[!] Error: Resume content cannot be empty.")
        return

    # 4. Engine selection
    print("\n[4/4] Select AI Screening Engine:")
    print("  1. Auto (Gemini if key configured, otherwise Local NLP)")
    print("  2. Local Semantic NLP (Offline, Instant)")
    print("  3. Google Gemini 1.5 Flash (Requires API Key)")
    engine_choice = input("Enter choice (1, 2, or 3) [Default: 1]: ").strip() or "1"
    engine_mode = "auto"
    if engine_choice == "2":
        engine_mode = "local"
    elif engine_choice == "3":
        engine_mode = "gemini"

    print("\n[+] Analyzing candidate fit... Please wait...")
    cand_info = DocumentParser.extract_candidate_info(resume_text, filename)
    result = ScreenerEngine.screen_resume(
        resume_text=resume_text,
        job_text=job_text,
        engine_mode=engine_mode,
        candidate_info=cand_info
    )

    # Display Evaluation Report
    print("\n" + "=" * 60)
    print("                CANDIDATE SCREENING REPORT                  ")
    print("=" * 60)
    print(f" Candidate Name     : {result.get('candidate_name', 'N/A')}")
    print(f" Contact Email      : {cand_info.get('email', 'N/A')}")
    print(f" Contact Phone      : {cand_info.get('phone', 'N/A')}")
    print(f" Target Position    : {job_title}")
    print(f" Engine Used        : {result.get('engine', 'Unknown')}")
    print(f" Overall Match      : {result.get('overall_score', 0)}%  -->  [{result.get('verdict', 'N/A')}]")
    print("-" * 60)

    scores = result.get("scores_breakdown", {})
    print(" Competency Breakdown:")
    print(f"   * Skills Fit         : {scores.get('skills_score', 0)}%")
    print(f"   * Experience Fit     : {scores.get('experience_score', 0)}%")
    print(f"   * Relevance          : {scores.get('semantic_score', 0)}%")
    print(f"   * Education          : {scores.get('education_score', 0)}%")
    print(f"   * ATS Compatibility  : {scores.get('ats_score', 0)}%")
    print("-" * 60)

    print("\n Executive Summary:")
    print(f"   {result.get('summary', '')}")
    print(f"\n Career Assessment:")
    print(f"   {result.get('experience_assessment', '')}")

    print("\n Matched Skills:")
    matched = result.get("matched_skills", [])
    print("   [+] " + (", ".join(matched) if matched else "None directly matched"))

    print("\n Missing Required Skills:")
    missing = result.get("missing_skills", [])
    print("   [-] " + (", ".join(missing) if missing else "All required skills present!"))

    print("\n Key Strengths:")
    for s in result.get("strengths", []):
        print(f"   ✓ {s}")

    print("\n Red Flags / Gaps:")
    for w in result.get("weaknesses", []):
        print(f"   ! {w}")

    print("\n Recommended Interview Questions:")
    for idx, q in enumerate(result.get("interview_questions", []), 1):
        print(f"   Q{idx} [{q.get('category', 'Technical')}]: {q.get('question')}")
        print(f"       -> Evaluation Guide: {q.get('expected_answer_guide')}")

    print("=" * 60)
    print("Screening analysis complete!\n")

if __name__ == "__main__":
    run_interactive_screener()
