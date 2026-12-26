#!/usr/bin/env python3
import sys
import os
import django

sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'refugis_lliures.settings')
django.setup()

from firebase_admin import auth

def add_admin(uid):
    try:
        user = auth.get_user(uid)
    except auth.UserNotFoundError:
        print(f"✗ Error: Usuari {uid} no trobat")
        return False
    except Exception as e:
        print(f"✗ Error: {str(e)}")
        return False

    try:
        from apps.accounts import services
        from apps.core.rls import system_context
        with system_context():
            services.ensure_user(uid)
        print(f"✓ Perfil de {uid} assegurat a PostgreSQL")
    except Exception as e:
        print(f"✗ Error creant el perfil a PostgreSQL ({type(e).__name__}); torna a executar 'add'")
        return False

    try:
        current_claims = user.custom_claims or {}
        current_claims['role'] = 'admin'
        auth.set_custom_user_claims(uid, current_claims)
        auth.revoke_refresh_tokens(uid)
        print(f"✓ Usuari {uid} ({user.email}) ara és administrador")
        print("⚠️  Les seves sessions s'han tancat: ha de tornar a iniciar sessió")
        return True
    except Exception as e:
        print(f"✗ Error: {str(e)}")
        return False


def remove_admin(uid):
    try:
        user = auth.get_user(uid)
        current_claims = user.custom_claims or {}
        
        if 'role' in current_claims:
            del current_claims['role']
        auth.set_custom_user_claims(uid, current_claims)
        try:
            auth.revoke_refresh_tokens(uid)
        except Exception as e:
            print(f"✗ Rol retirat, però les sessions continuen obertes (fins a 1 h) ({type(e).__name__}); "
                  "torna a executar 'remove'")
            return False
        
        print(f"✓ Permisos d'admin eliminats per {uid} ({user.email})")
        print("⚠️  Les seves sessions s'han tancat: ha de tornar a iniciar sessió")
        return True
    except auth.UserNotFoundError:
        print(f"✗ Error: Usuari {uid} no trobat")
        return False
    except Exception as e:
        print(f"✗ Error: {str(e)}")
        return False


def check_admin(uid):
    try:
        user = auth.get_user(uid)
        claims = user.custom_claims or {}
        is_admin = claims.get('role') == 'admin'
        
        print(f"Usuari: {user.email}")
        print(f"UID: {uid}")
        print(f"Admin: {'✓ Sí' if is_admin else '✗ No'}")
        print(f"Custom Claims: {claims}")
        return is_admin
    except auth.UserNotFoundError:
        print(f"✗ Error: Usuari {uid} no trobat")
        return False
    except Exception as e:
        print(f"✗ Error: {str(e)}")
        return False


def list_users():
    try:
        page = auth.list_users()
        users_info = []
        
        while page:
            for user in page.users:
                claims = user.custom_claims or {}
                is_admin = claims.get('role') == 'admin'
                users_info.append({
                    'uid': user.uid,
                    'email': user.email,
                    'admin': is_admin
                })
            page = page.get_next_page()
        
        print(f"\n{'UID':<30} {'Email':<35} {'Admin':<10}")
        print("-" * 80)
        for user_info in users_info:
            admin_status = '✓ Sí' if user_info['admin'] else '✗ No'
            print(f"{user_info['uid']:<30} {user_info['email']:<35} {admin_status:<10}")
        
        total = len(users_info)
        admins = sum(1 for u in users_info if u['admin'])
        print(f"\nTotal usuaris: {total}")
        print(f"Administradors: {admins}")
        
        return users_info
    except Exception as e:
        print(f"✗ Error llistant usuaris: {str(e)}")
        return []


ACTIONS = {'add': add_admin, 'remove': remove_admin, 'check': check_admin}


def main():
    if len(sys.argv) < 2:
        print("Gestió d'Administradors - Refugis Lliures")
        print("\nÚs:")
        print("  python manage_admins.py add <uid>       - Afegir admin")
        print("  python manage_admins.py remove <uid>    - Eliminar admin")
        print("  python manage_admins.py check <uid>     - Comprovar admin")
        print("  python manage_admins.py list            - Llistar tots els usuaris")
        print("\nExemples:")
        print("  python manage_admins.py add abc123def456")
        print("  python manage_admins.py check abc123def456")
        print("  python manage_admins.py list")
        sys.exit(1)
    
    action = sys.argv[1].lower()
    
    if action in ACTIONS:
        if len(sys.argv) != 3:
            print("✗ Error: Especifica el UID de l'usuari")
            sys.exit(1)
        ACTIONS[action](sys.argv[2])
    
    elif action == "list":
        list_users()
    
    else:
        print(f"✗ Error: Acció '{action}' no reconeguda")
        print("Accions vàlides: add, remove, check, list")
        sys.exit(1)


if __name__ == "__main__":
    main()
