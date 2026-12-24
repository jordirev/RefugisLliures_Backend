"""
Job diari: passa els visitants d'ahir a `user_visited_refuges` i purga les visites de més de 12 mesos (§8.3). Amb
`--date YYYY-MM-DD` processa un altre dia passat (recuperar un dia que va fallar). Surt amb codi != 0 (`CommandError`)
si falla, perquè el job de GitHub Actions ho detecti (D28).
"""
import logging

from django.core.management.base import BaseCommand, CommandError

from apps.core.timezone_utils import get_madrid_today
from apps.visits import services

logger = logging.getLogger(__name__)


def _past_day(text):
    try:
        day = services.parse_visit_date(text)
    except services.InvalidDateFormat:
        raise CommandError('--date ha de ser una data YYYY-MM-DD') from None
    if day >= get_madrid_today():
        raise CommandError('--date ha de ser un dia anterior a avui')
    return day


class Command(BaseCommand):
    help = "Processa les visites d'ahir (o les de --date) i purga les visites antigues (>12 mesos)"

    def add_arguments(self, parser):
        parser.add_argument('--date', help='Dia passat a processar en lloc d\'ahir (YYYY-MM-DD)')

    def handle(self, *args, **options):
        day = _past_day(options['date']) if options['date'] is not None else None
        which = f'del {day}' if day else "d'ahir"
        self.stdout.write(self.style.NOTICE(f'Processant visites {which}...'))
        try:
            stats = services.process_yesterday_visits(day)
        except Exception as exc:
            logger.exception('Error en processar les visites %s', which)
            raise CommandError(f'Error en processar les visites {which}') from exc
        try:
            purged = services.purge_old_visits()
        except Exception as exc:
            logger.exception('Error en purgar les visites antigues')
            raise CommandError('Error en purgar les visites antigues') from exc
        self.stdout.write(self.style.SUCCESS(f'Visites {which} processades correctament'))
        self.stdout.write(f'Visites processades: {stats["processed_visits"]}')
        self.stdout.write(f'Refugis actualitzats: {stats["updated_refuges"]}')
        self.stdout.write(f'Total visitants afegits: {stats["total_visitors_added"]}')
        self.stdout.write(f'Visites antigues purgades: {purged}')
