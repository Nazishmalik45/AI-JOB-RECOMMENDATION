"""Skill-gap analysis and learning-resource lookup."""


def courses_for_skills(missing_skills, courses_df):
    """Return learning resources for each missing skill (if any are known)."""
    out = []
    for skill in missing_skills:
        rows = courses_df[courses_df["skill"] == skill]
        for _, r in rows.iterrows():
            out.append({
                "skill": skill,
                "title": r["course_title"],
                "provider": r["provider"],
                "url": r["url"],
            })
    return out
