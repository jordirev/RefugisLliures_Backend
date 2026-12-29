from django.core.management.base import BaseCommand, CommandError

from apps.renovations import services


class Command(BaseCommand):
    help = "Tanca les reformes que han passat de data i avisa qui les va organitzar i qui hi va participar"

    def handle(self, *args, **options):
        closed, failed = services.close_ended_renovations()
        self.stdout.write(f'Reformes tancades: {closed}')
        if failed:
            raise CommandError(f"No s'han pogut tancar {failed} reformes")
