from django.apps import AppConfig


class WhatsappConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'api.whatsapp'

    def ready(self):
        from django.db.models.signals import post_save

        from api.authenticate.models import UserProfile

        post_save.connect(
            _link_contacts_when_phones_saved,
            sender=UserProfile,
            dispatch_uid="whatsapp-link-contacts-on-profile-phones",
        )


def _link_contacts_when_phones_saved(sender, instance, **kwargs):
    update_fields = kwargs.get("update_fields")
    if update_fields is not None and "_phone_numbers" not in update_fields:
        return
    from api.whatsapp.access import link_unlinked_contacts_for_profile

    link_unlinked_contacts_for_profile(instance)
