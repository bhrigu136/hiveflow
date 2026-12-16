"""Growth tracker defaults."""


# ─── Template Seed Data

CAREER_90DAY_DSA_TOPICS = [
    ("Arrays", 15),
    ("Strings", 12),
    ("Hash Maps", 12),
    ("Linked Lists", 10),
    ("Stacks", 8),
    ("Queues", 8),
    ("Trees", 12),
    ("BST", 8),
    ("Heaps", 8),
    ("Recursion", 10),
    ("Backtracking", 10),
    ("Graphs", 15),
    ("Dynamic Programming", 22),
]

CAREER_90DAY_SQL_TOPICS = [
    ("Basic Queries", 15),
    ("Joins", 15),
    ("Group By", 10),
    ("Aggregations", 10),
    ("Subqueries", 10),
    ("CTEs", 10),
    ("Window Functions", 12),
    ("Case Studies", 10),
    ("Interview Questions", 8),
]

CAREER_90DAY_DS_TOPICS = [
    ("NumPy", 100),
    ("Pandas", 100),
    ("Data Cleaning", 100),
    ("EDA", 100),
    ("Visualization", 100),
    ("Statistics", 100),
    ("Machine Learning Basics", 100),
    ("Linear Regression", 100),
    ("Logistic Regression", 100),
    ("Random Forest", 100),
    ("Project Development", 100),
]

CAREER_90DAY_SKILLS = [
    "Python",
    "SQL",
    "DSA",
    "Next.js",
    "React",
    "TypeScript",
    "APIs",
    "Database Design",
    "Data Science",
    "Machine Learning",
    "Communication",
    "Interview Skills",
]

CAREER_90DAY_WEEKLY_PLAN = [
    {"weeks": "1–2", "topics": ["Arrays", "Strings", "NumPy"]},
    {"weeks": "3–4", "topics": ["Hash Maps", "Linked Lists", "Pandas"]},
    {"weeks": "5–6", "topics": ["Stacks", "Queues", "Data Cleaning"]},
    {"weeks": "7–8", "topics": ["Trees", "BST", "EDA"]},
    {"weeks": "9–10", "topics": ["Graphs", "SQL Advanced", "Machine Learning"]},
    {
        "weeks": "11–12",
        "topics": ["Dynamic Programming", "Interview Preparation", "Project Building"],
    },
    {"weeks": "13", "topics": ["Revision", "Mock Interviews", "Resume Improvement"]},
]

CAREER_90DAY_GOALS = {
    "primary": "Get a Software Engineer, Next.js Developer, Full Stack Developer, Data Analyst, or Data Science role within 90 days.",
    "metrics": [
        {"name": "DSA Problems Solved", "target": 150, "source": "dsa"},
        {"name": "SQL Questions Solved", "target": 100, "source": "sql"},
        {"name": "Job Applications Submitted", "target": 300, "source": "jobs"},
        {"name": "Interviews Attended", "target": 10, "source": "interviews"},
        {"name": "Data Science Project", "target": 1, "source": "ds_project"},
        {"name": "Next.js Expertise Improved", "target": 100, "source": "skill_nextjs"},
        {"name": "Resume & Portfolio Updated", "target": 100, "source": "manual"},
    ],
}

CAREER_90DAY_DAILY_CHECKBOXES = [
    {"key": "dsa", "label": "DSA Completed"},
    {"key": "sql", "label": "SQL Completed"},
    {"key": "nextjs", "label": "Next.js Learning"},
    {"key": "datascience", "label": "Data Science Learning"},
]

CAREER_90DAY_DAILY_METRICS = [
    {"key": "jobs_submitted", "label": "Job Applications Submitted", "type": "number"},
    {"key": "leetcode_solved", "label": "LeetCode Problems Solved", "type": "number"},
    {"key": "study_hours", "label": "Study Hours", "type": "number"},
]
