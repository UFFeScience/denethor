from denethor.core.model import Provider, ProviderConfiguration
from denethor.core.repository import ProviderRepository, ProviderConfigurationRepository

class ProviderService:
    def __init__(self, provider_repo: ProviderRepository, provider_conf_repo: ProviderConfigurationRepository):
        self.provider_repo = provider_repo
        self.provider_conf_repo = provider_conf_repo


    def get_or_create(self, providers_dict: dict) -> list[Provider]:
        """Register the providers and their configurations that the database does not have yet.

        A provider is looked up by its tag and a configuration by its provider and memory size. A row that exists
        is kept as it is: a different name, timeout, vCPU or storage in ``providers_dict`` creates no row and
        changes none. A new configuration takes the values of ``providers_dict``.
        """
        providers: list[Provider] = []

        for prov in providers_dict:
            provider_model = Provider(
                provider_name=prov["provider_name"],
                provider_tag=prov["provider_tag"],
            )

            provider_db, created = self.provider_repo.get_or_create(provider_model)
            print(f'{"Saving" if created else "Retrieving"} Provider: {provider_db}')

            for conf in prov["configurations"]:
                provider_conf_model = ProviderConfiguration(
                    provider_id=provider_db.provider_id,
                    timeout=conf["timeout"],
                    # run metadata files written before workflow_spec.json name this key "cpu"
                    vcpu=conf["vcpu"] if "vcpu" in conf else conf["cpu"],
                    memory_mb=conf["memory_mb"],
                    storage_mb=conf["storage_mb"],
                )
                provider_conf_db, created_conf = self.provider_conf_repo.get_or_create(
                    provider_conf_model
                )

                print(
                    f'{"Saving" if created_conf else "Retrieving"} Provider Configuration: {provider_conf_db}'
                )

            providers.append(provider_db)

        return providers


    def get_by_name(self, provider_name: str) -> Provider:

        if not provider_name:
            raise ValueError("Provider name is required!")
        
        provider_db = self.provider_repo.get_by_name(provider_name)
        if not provider_db:
            raise ValueError(f"Provider {provider_name} not found in Database!")
        return provider_db

    def get_by_tag(self, provider_tag: str) -> Provider:
        if not provider_tag:
            raise ValueError("Provider tag is required!")
        
        provider_db = self.provider_repo.get_by_tag(provider_tag)
        if not provider_db:
            raise ValueError(f"Provider with tag {provider_tag} not found in Database!")
        return provider_db