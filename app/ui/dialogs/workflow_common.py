"""Shared controls for the local document workflows."""
from PyQt6.QtCore import QEventLoop, QIODevice, QSaveFile
from PyQt6.QtWidgets import QDialogButtonBox, QMessageBox, QPushButton

from app.state.document_job import DocumentJob
from app.ui.dialogs.responsive import fit_dialog
from app.ui.job_progress import JobProgressDialog
from app.ui import messages


def run_work(parent, title, work, *, source=None, password=None):
    job = DocumentJob(0, source, password, work, title)
    results = []
    loop = QEventLoop()
    def completed(_revision, result):
        results.append(result)
        loop.quit()
    job.completed.connect(completed)
    progress = JobProgressDialog(title, job, parent)
    fit_dialog(progress)
    progress.show()
    job.start()
    try:
        loop.exec()
    finally:
        if not results:
            job.cancel()
        job.wait()
        progress.deleteLater()
    if not results or results[0].cancelled:
        return None
    if not results[0].ok:
        messages.report(parent, title, "", results[0].message)
        return None
    return results[0].payload


def button(layout, label, slot):
    control = QPushButton(label)
    control.clicked.connect(slot)
    layout.addWidget(control)
    return control


def finish_buttons(dialog, layout, label):
    buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
    confirm = buttons.button(QDialogButtonBox.StandardButton.Ok)
    confirm.setText(label)
    buttons.accepted.connect(dialog.accept)
    buttons.rejected.connect(dialog.reject)
    layout.addWidget(buttons)
    return confirm


def write_file(path, data):
    target = QSaveFile(str(path))
    if not target.open(QIODevice.OpenModeFlag.WriteOnly):
        raise OSError(target.errorString())
    if target.write(data) != len(data) or not target.commit():
        raise OSError(target.errorString())
