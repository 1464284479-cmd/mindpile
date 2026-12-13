from __future__ import annotations

import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PROJECT_ROOT))

import app_db


def main() -> None:
    app_db.init_db()
    _, token = app_db.register_user(
        "pilo_demo_user",
        "securepass123",
        {
            "display_name": "Pilo 演示",
            "focus_goal": "完成论文并改善重要沟通",
            "preferences": {"response_style": "concise"},
        },
    )
    print(token)


if __name__ == "__main__":
    main()
