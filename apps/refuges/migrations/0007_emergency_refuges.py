"""
Passa a tipus `emergence` els refugis que ja són a la BD i tenen un enllaç de la FEEC, i dos de la UEC: el Mataró
(Jardí Mataró) i el de Baborte (Cinquantenari). Decisió del PO, 25/12/2026.

Amb la BD buida no fa res: `load_refuges` ja carrega el catàleg amb aquest tipus. La reversa conserva els tipus nous.
"""
from django.db import migrations

from apps.core.migration_utils import PostgresRunSQL

SQL = r"""
UPDATE refuges.refuges r SET type = 'emergence'
 WHERE EXISTS (SELECT 1 FROM refuges.refuge_links l
                WHERE l.refuge_id = r.id
                  AND (l.url ~ '^https?://(www\.)?feec\.cat/'
                       OR l.url IN (
                          'https://www.refuges.info/point/4929/cabane-non-gardee/refuge-Mataro/',
                          'https://www.refuges.info/point/5345/cabane-non-gardee/refuge-de-Baborte-del-Cinquantenari/')))
"""


class Migration(migrations.Migration):

    dependencies = [('refuges', '0006_external_source_url')]

    operations = [PostgresRunSQL(sql=SQL, reverse_sql=migrations.RunSQL.noop)]
