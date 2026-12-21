"""O que a tela da importação ainda não recebeu. Cada aba aberta tem o seu `Feed`.

Tudo sai do banco, por posição: a tela que abre no meio, ou que cai e volta, recebe da primeira linha em diante.

    {"type": "job", "job": {...}}      a situação e os contadores, quando mudam
    {"type": "reset"}                  as linhas foram refeitas: limpe a grade, elas vêm de novo
    {"type": "rows", "rows": [...]}    até 100 linhas, na ordem da planilha
    {"type": "gone"}                   a importação não existe (ou não é desta pessoa)
"""
from starrp.models import ImportJob, ImportRow
from starrp.serializers.imports import ImportJobDetailSerializer, row_payload
from starrp.services.imports import jobs

PAGE = 100
Status = ImportJob.Status


class Feed:
    def __init__(self, job_id):
        self.job_id = job_id
        self.revision = None
        self.sent = 0  # última posição enviada
        self.saved = 0  # durante a gravação: última posição cujo resultado já foi
        self.last = None

    def next(self, user):
        """(eventos, ainda tem mais agora?, está andando?). Use no contexto da conta."""
        job = jobs.visible(user).filter(pk=self.job_id).first()
        if job is None:
            return [{"type": "gone"}], False, False
        events = []
        if job.revision != self.revision:
            if self.revision is not None:
                events.append({"type": "reset"})
            self.revision, self.sent, self.saved = job.revision, 0, 0
        if job.status != Status.SAVING:
            self.saved = 0
        rows = self._rows(job)
        if rows:
            events.append({"type": "rows", "rows": [row_payload(row) for row in rows]})
        state = ImportJobDetailSerializer(job).data
        if state != self.last:
            self.last = state
            events.append({"type": "job", "job": state})
        return events, len(rows) >= PAGE, job.status in ImportJob.BUSY

    def _rows(self, job):
        base = ImportRow.all_objects.filter(job_id=job.pk).order_by("position")
        new = base.filter(position__gt=self.sent)
        if job.status == Status.READING:  # só até onde o worker já conferiu
            new = new.filter(position__lte=job.cursor)
        rows = list(new[:PAGE])
        if rows:
            self.sent = rows[-1].position
            return rows
        if job.status == Status.SAVING:  # a grade já está completa: manda o resultado de cada linha gravada
            rows = list(base.filter(position__gt=self.saved, position__lte=job.cursor)
                        .exclude(status=ImportRow.Status.PENDING)[:PAGE])
            if rows:
                self.saved = rows[-1].position
        return rows
