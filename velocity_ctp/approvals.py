"""Who may approve a document: one rule for the app's own approvals and for Frappe workflows.

- Nobody approves a document they created, except the user "Administrator" (no other user or role,
  System Manager included). A self-approval by Administrator is recorded in the timeline.
- A document created by Administrator can be approved (or rejected) only by Administrator: other approvers
  do not get the actions, in the form, in Frappe's workflow transitions or in the Workflow Action list.

Every other rule (roles, sequence, limits, reasons) stays with the document or workflow.
Workflow hooks are registered in hooks.py ("*" validate and on_change, Workflow Action before_insert, and
the get_transitions override).
"""

from __future__ import annotations

import frappe
from frappe import _

ADMIN = "Administrator"
SELF_APPROVED = "Self-approved by Administrator"
SELF_REJECTED = "Self-rejected by Administrator"


def may_approve(doc, user: str | None = None) -> bool:
	"""True if the user may approve or reject this document (the creator rule only; roles are checked elsewhere)."""
	user = user or frappe.session.user
	owner = doc.get("owner")
	if owner == ADMIN:
		return user == ADMIN
	return user != owner


def check_approver(doc, user: str | None = None) -> None:
	"""Throw unless the user may approve or reject this document."""
	if may_approve(doc, user):
		return
	label = f"{_(doc.doctype)} {frappe.bold(doc.name)}"
	if doc.get("owner") == ADMIN:
		message = _("{0} was created by Administrator, so only Administrator can approve or reject it.")
	else:
		message = _("You created {0}, so you cannot approve it. Another approver must approve it.")
	frappe.throw(message.format(label), frappe.PermissionError, title=_("Self-Approval Not Allowed"))


def may_reject(doc, user: str | None = None) -> bool:
	"""Rejecting follows the document's own rule, except that only Administrator rejects Administrator's."""
	return doc.get("owner") != ADMIN or (user or frappe.session.user) == ADMIN


def check_rejecter(doc, user: str | None = None) -> None:
	if not may_reject(doc, user):
		frappe.throw(
			_("{0} was created by Administrator, so only Administrator can approve or reject it.").format(
				f"{_(doc.doctype)} {frappe.bold(doc.name)}"
			),
			frappe.PermissionError,
			title=_("Not Allowed"),
		)


def is_self_approval(doc, user: str | None = None) -> bool:
	return (user or frappe.session.user) == ADMIN and doc.get("owner") == ADMIN


def note_self_approval(doc, action: str = "Approve", step: str | None = None) -> None:
	"""Timeline comment when Administrator approves (or rejects) their own document."""
	if not is_self_approval(doc):
		return
	text = SELF_REJECTED if action == "Reject" else SELF_APPROVED
	doc.add_comment("Info", f"{text} ({step})" if step else text)


# ----------------------------------------------------------------------------------------------
# Frappe workflows
# ----------------------------------------------------------------------------------------------


def _workflow(doctype: str):
	from frappe.model.workflow import get_workflow_name

	name = get_workflow_name(doctype)
	return frappe.get_cached_doc("Workflow", name) if name else None


def _approval_transition(doc):
	"""The approval transition (one without self-approval) that this save makes, if any."""
	if getattr(doc, "doctype", None) in ("Workflow", "Workflow Action") or doc.is_new():
		return None
	workflow = _workflow(doc.doctype)
	if not workflow:
		return None
	before = doc.get_doc_before_save()
	field = workflow.workflow_state_field
	old, new = (before.get(field) if before else None), doc.get(field)
	if not old or old == new:
		return None
	return next(
		(
			t
			for t in workflow.transitions
			if t.state == old and t.next_state == new and not t.allow_self_approval
		),
		None,
	)


def validate_workflow_approval(doc, method=None) -> None:
	"""doc_events "*" validate: refuse a workflow approval of Administrator's document by another user."""
	transition = _approval_transition(doc)
	if not transition:
		return
	check_approver(doc)
	if is_self_approval(doc):
		doc.flags.velocity_self_approval = (
			transition.action,
			f"{_(transition.action)}: {_(transition.state)}",
		)


def note_workflow_approval(doc, method=None) -> None:
	"""doc_events "*" on_change: timeline comment for a workflow self-approval by Administrator."""
	pending = doc.flags.pop("velocity_self_approval", None) if doc.flags else None
	if not pending:
		return
	note_self_approval(doc, *pending)
	# Close the Workflow Action that waited on Administrator (Frappe matches actions by approver role).
	wa, role = frappe.qb.DocType("Workflow Action"), frappe.qb.DocType("Workflow Action Permitted Role")
	state = doc.get(_workflow(doc.doctype).workflow_state_field)
	names = (
		frappe.qb.from_(wa)
		.join(role)
		.on(role.parent == wa.name)
		.select(wa.name)
		.where(
			(wa.reference_doctype == doc.doctype)
			& (wa.reference_name == doc.name)
			& (wa.status == "Open")
			& (wa.workflow_state != state)
			& (role.role == ADMIN)
		)
	).run(pluck=True)
	if names:
		frappe.qb.update(wa).set(wa.status, "Completed").set(wa.completed_by, ADMIN).set(
			wa.completed_by_role, ADMIN
		).where(wa.name.isin(names)).run()


@frappe.whitelist()
def get_transitions(doc, workflow=None, raise_exception: bool = False) -> list[dict]:
	"""Frappe's get_transitions (the workflow buttons on a form), without the approval actions on a
	document created by Administrator for anyone but Administrator."""
	from frappe.model.document import Document
	from frappe.model.workflow import get_transitions as frappe_get_transitions

	if not isinstance(doc, Document):
		doc = frappe.get_doc(frappe.parse_json(doc))
		doc.load_from_db()
	transitions = frappe_get_transitions(doc, workflow, raise_exception)
	if doc.get("owner") != ADMIN or frappe.session.user == ADMIN:
		return transitions
	return [t for t in transitions if t.get("allow_self_approval")]


def workflow_action_before_insert(doc, method=None) -> None:
	"""Workflow Action list: an approval waiting on Administrator's document is shown to Administrator only.
	The approver roles are replaced by the role "Administrator", which only that user has."""
	if frappe.db.get_value(doc.reference_doctype, doc.reference_name, "owner") != ADMIN:
		return
	workflow = _workflow(doc.reference_doctype)
	if not workflow:
		return
	approval_roles = {
		t.allowed for t in workflow.transitions if t.state == doc.workflow_state and not t.allow_self_approval
	}
	if not approval_roles.intersection(r.role for r in doc.permitted_roles):
		return
	doc.permitted_roles = [r for r in doc.permitted_roles if r.role not in approval_roles]
	doc.append("permitted_roles", {"role": ADMIN})
