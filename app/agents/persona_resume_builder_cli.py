import os
import sys

# ensure path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from app.agents.persona_resume_builder import PersonaResumeBuilder


def main():
    if len(sys.argv) < 3:
        print("Usage: python persona_resume_builder_cli.py <job_desc_file> <candidate_data_file> [output_file]")
        sys.exit(1)
    jd_path = sys.argv[1]
    cand_path = sys.argv[2]
    out_path = sys.argv[3] if len(sys.argv) > 3 else "tailored_resume.md"

    with open(jd_path) as f:
        jd = f.read()
    with open(cand_path) as f:
        cand = f.read()

    builder = PersonaResumeBuilder()
    analysis, result = builder.build_resume(jd, cand)
    with open(out_path, "w") as f:
        f.write(result)
    print(f"Wrote result to {out_path}")
    print(analysis)

if __name__ == "__main__":
    main()
