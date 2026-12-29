from enum import Enum

from .models import Kind

FALLBACK_LANGUAGE = 'en'
ANDROID_CHANNEL = 'avisos'


class Event(Enum):
    RENOVATION_DATES = Kind.RENOVATION_CHANGES, 'dates'
    RENOVATION_CANCELLED = Kind.RENOVATION_CHANGES, 'cancelled'
    RENOVATION_ON_VISIT = Kind.RENOVATION_ON_VISIT, 'on_visit'
    RENOVATION_JOINED = Kind.RENOVATION_JOINED, 'joined'
    RENOVATION_FINISHED = Kind.RENOVATION_FINISHED, 'finished'
    DOUBT_ANSWERED = Kind.DOUBT_ANSWERS, 'answered'
    PROPOSAL_TO_CHECK = Kind.PROPOSALS, 'to_check'
    PROPOSAL_APPROVED = Kind.PROPOSALS, 'approved'
    PROPOSAL_REJECTED = Kind.PROPOSALS, 'rejected'
    CONTENT_REMOVED = Kind.MODERATION, 'removed'

    @property
    def kind(self) -> Kind:
        return self.value[0]


TEXTS = {
    Event.RENOVATION_DATES: {
        'ca': ('Han canviat les dates de la reforma', '{refuge}: {dates}'),
        'es': ('Han cambiado las fechas de la reforma', '{refuge}: {dates}'),
        'en': ('The repair dates have changed', '{refuge}: {dates}'),
        'fr': ('Les dates des travaux ont changé', '{refuge} : {dates}'),
        'eu': ('Auzolanaren datak aldatu dira', '{refuge}: {dates}'),
        'gl': ('Cambiaron as datas da reforma', '{refuge}: {dates}'),
        'oc': ('An cambiat es dates dera reforma', '{refuge}: {dates}'),
        'pt': ('As datas da renovação mudaram', '{refuge}: {dates}'),
    },
    Event.RENOVATION_CANCELLED: {
        'ca': ("S'ha anul·lat la reforma", '{refuge}: {dates}'),
        'es': ('Se ha anulado la reforma', '{refuge}: {dates}'),
        'en': ('The repair has been cancelled', '{refuge}: {dates}'),
        'fr': ('Les travaux ont été annulés', '{refuge} : {dates}'),
        'eu': ('Auzolana bertan behera geratu da', '{refuge}: {dates}'),
        'gl': ('Anulouse a reforma', '{refuge}: {dates}'),
        'oc': ("S'a anullat era reforma", '{refuge}: {dates}'),
        'pt': ('A renovação foi cancelada', '{refuge}: {dates}'),
    },
    Event.RENOVATION_ON_VISIT: {
        'ca': ('Hi haurà una reforma quan hi vas', '{refuge}: {dates}'),
        'es': ('Habrá una reforma cuando vas', '{refuge}: {dates}'),
        'en': ('There will be a repair during your visit', '{refuge}: {dates}'),
        'fr': ('Il y aura des travaux pendant ta visite', '{refuge} : {dates}'),
        'eu': ('Auzolana egongo da zure bisitan', '{refuge}: {dates}'),
        'gl': ('Haberá unha reforma cando vas', '{refuge}: {dates}'),
        'oc': ('I aurà ua reforma quan i vas', '{refuge}: {dates}'),
        'pt': ('Vai haver uma renovação durante a tua visita', '{refuge}: {dates}'),
    },
    Event.RENOVATION_JOINED: {
        'ca': ("{person} s'ha apuntat a la teva reforma", '{refuge}: {dates}'),
        'es': ('{person} se ha apuntado a tu reforma', '{refuge}: {dates}'),
        'en': ('{person} has joined your repair', '{refuge}: {dates}'),
        'fr': ("{person} s'est inscrit à tes travaux", '{refuge} : {dates}'),
        'eu': ('{person} zure auzolanean sartu da', '{refuge}: {dates}'),
        'gl': ('{person} apuntouse á túa reforma', '{refuge}: {dates}'),
        'oc': ("{person} s'a apuntat ara tua reforma", '{refuge}: {dates}'),
        'pt': ('{person} juntou-se à tua renovação', '{refuge}: {dates}'),
    },
    Event.RENOVATION_FINISHED: {
        'ca': ('La reforma ha acabat', '{refuge}: tens fotos de com ha quedat? Penja-les'),
        'es': ('La reforma ha terminado', '{refuge}: ¿tienes fotos de cómo ha quedado? Súbelas'),
        'en': ('The repair is finished', '{refuge}: got photos of how it turned out? Add them'),
        'fr': ('Les travaux sont terminés', '{refuge} : tu as des photos du résultat ? Ajoute-les'),
        'eu': ('Auzolana amaitu da', '{refuge}: nola geratu den erakusten duen argazkirik baduzu? Igo'),
        'gl': ('A reforma rematou', '{refuge}: tes fotos de como quedou? Súbeas'),
        'oc': ('Era reforma a acabat', '{refuge}: as fòtos de com a demorat? Penja-les'),
        'pt': ('A renovação terminou', '{refuge}: tens fotos de como ficou? Partilha-as'),
    },
    Event.DOUBT_ANSWERED: {
        'ca': ('Han respost el teu dubte', '{refuge}'),
        'es': ('Han respondido a tu duda', '{refuge}'),
        'en': ('Your question has an answer', '{refuge}'),
        'fr': ('On a répondu à ta question', '{refuge}'),
        'eu': ('Zure galderari erantzun diote', '{refuge}'),
        'gl': ('Responderon á túa dúbida', '{refuge}'),
        'oc': ('An responut ath tòn dobte', '{refuge}'),
        'pt': ('Responderam à tua dúvida', '{refuge}'),
    },
    Event.PROPOSAL_TO_CHECK: {
        'ca': ("S'ha pujat la teva proposta: revisa-la", "{refuge}: comprova'n el municipi, la regió i l'altitud"),
        'es': ('Se ha subido tu propuesta: revísala', '{refuge}: comprueba el municipio, la región y la altitud'),
        'en': ('Your proposal is uploaded: check it', '{refuge}: check the town, region and altitude'),
        'fr': ('Ta proposition est envoyée : vérifie-la', "{refuge} : vérifie la commune, la région et l'altitude"),
        'eu': ('Zure proposamena igo da: berrikusi', '{refuge}: egiaztatu udalerria, eskualdea eta altitudea'),
        'gl': ('Subiuse a túa proposta: revísaa', '{refuge}: comproba o concello, a rexión e a altitude'),
        'oc': ("S'a pujat era tua proposta: repassa-la", "{refuge}: compròva eth municipi, era region e era altitud"),
        'pt': ('A tua proposta foi enviada: revê-a', '{refuge}: verifica o município, a região e a altitude'),
    },
    Event.PROPOSAL_APPROVED: {
        'ca': ("S'ha aprovat la teva proposta", '{refuge}'),
        'es': ('Se ha aprobado tu propuesta', '{refuge}'),
        'en': ('Your proposal has been approved', '{refuge}'),
        'fr': ('Ta proposition a été acceptée', '{refuge}'),
        'eu': ('Zure proposamena onartu da', '{refuge}'),
        'gl': ('Aprobouse a túa proposta', '{refuge}'),
        'oc': ("S'a aprovat era tua proposta", '{refuge}'),
        'pt': ('A tua proposta foi aprovada', '{refuge}'),
    },
    Event.PROPOSAL_REJECTED: {
        'ca': ("S'ha rebutjat la teva proposta", '{refuge}'),
        'es': ('Se ha rechazado tu propuesta', '{refuge}'),
        'en': ('Your proposal has been rejected', '{refuge}'),
        'fr': ('Ta proposition a été refusée', '{refuge}'),
        'eu': ('Zure proposamena baztertu da', '{refuge}'),
        'gl': ('Rexeitouse a túa proposta', '{refuge}'),
        'oc': ("S'a refusat era tua proposta", '{refuge}'),
        'pt': ('A tua proposta foi rejeitada', '{refuge}'),
    },
    Event.CONTENT_REMOVED: {
        'ca': ('Hem retirat un contingut teu', "Toca per veure'n el motiu"),
        'es': ('Hemos retirado un contenido tuyo', 'Toca para ver el motivo'),
        'en': ('We have removed something you posted', 'Tap to see why'),
        'fr': ("Nous avons retiré l'un de tes contenus", 'Touche pour voir la raison'),
        'eu': ('Zure eduki bat kendu dugu', 'Ukitu arrazoia ikusteko'),
        'gl': ('Retiramos un contido teu', 'Toca para ver o motivo'),
        'oc': ('Auem retirat un contengut tòn', 'Tòca entà veir eth motiu'),
        'pt': ('Retirámos um conteúdo teu', 'Toca para ver o motivo'),
    },
}

SOMEONE = {'ca': 'Algú', 'es': 'Alguien', 'en': 'Someone', 'fr': "Quelqu'un", 'eu': 'Norbait', 'gl': 'Alguén',
           'oc': 'Quauquarrés', 'pt': 'Alguém'}


def format_dates(ini, fin) -> str:
    if ini == fin:
        return f'{ini:%d/%m/%Y}'
    start = f'{ini:%d/%m}' if ini.year == fin.year else f'{ini:%d/%m/%Y}'
    return f'{start} - {fin:%d/%m/%Y}'


def render(event: Event, language: str, *, refuge: str = '', dates: str = '', person: str = '') -> tuple[str, str]:
    language = language if language in SOMEONE else FALLBACK_LANGUAGE
    title, body = TEXTS[event][language]
    values = {'refuge': refuge, 'dates': dates, 'person': person or SOMEONE[language]}
    return title.format(**values), body.format(**values)
