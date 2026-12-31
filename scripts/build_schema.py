"""Build a reproducible schema for a new Supabase project."""
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
FILES=['schema.sql','migration_assignments.sql','migration_english.sql','migration_chem_practice.sql','migration_chinese.sql','migration_papers.sql','migration_teacher_system.sql','migration_teacher_subject_lock.sql','migration_20261231_reliability.sql']
if __name__=='__main__':
    out=ROOT/'install.sql'
    out.write_text('\n\n'.join('-- File '+f+'\n'+(ROOT/f).read_text() for f in FILES))
    print(out)
