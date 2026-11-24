"""About ten invented people for Settings, People (the Directory): with managers and departments.

Names and emails are made up (``@example.invalid`` never delivers). The five names the demo
invoices use as requestors are among them. One person is inactive, so every state shows.
"""

from __future__ import annotations

from ap.app.demo import DemoContext

# (name, department, manager, active)
PEOPLE: list[tuple[str, str, str | None, bool]] = [
    ("Morgan Placeholder", "Finance", None, True),
    ("Pat Example", "Accounts Payable", "Morgan Placeholder", True),
    ("Sam Sample", "Accounts Payable", "Pat Example", True),
    ("Quinn Fictional", "Operations", None, True),
    ("Alex Placeholder", "Operations", "Quinn Fictional", True),
    ("Robin Testcase", "IT", "Quinn Fictional", True),
    ("Jordan Demo", "Facilities", "Quinn Fictional", True),
    ("Casey Imaginary", "Procurement", "Morgan Placeholder", True),
    ("Taylor Mockup", "Procurement", "Casey Imaginary", True),
    ("Riley Retired", "Operations", "Quinn Fictional", False),
]


def email(name: str) -> str:
    return name.lower().replace(" ", ".") + "@example.invalid"


def seed(ctx: DemoContext) -> None:
    for name, department, manager, active in PEOPLE:
        ctx.store.add_record(
            "settings", "person", name,
            {"name": name, "email": email(name), "manager": manager,
             "department": department, "active": active},
            by=ctx.user, note="Person added (made up)")
