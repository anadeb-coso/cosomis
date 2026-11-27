from email.policy import default
from django.db import models
import locale
from django.utils.translation import gettext_lazy as _
from django.db.models.signals import m2m_changed, post_save
from typing import TypeVar, Any
from django.db.models import Q, Prefetch
from django.contrib.auth import get_user_model
from datetime import date, timedelta

from administrativelevels.models import AdministrativeLevel, CVD
from subprojects import SUB_PROJECT_TYPE_DESIGNATION
from cosomis.customers_fields import *
from cosomis.types import _QS
from cosomis.models_base import BaseModel, ExternalIdMixin, SoftDeleteMixin
from administrativelevels.functions_adl import get_cascade_villages_ids_by_administrative_level_id
from cosomis.constants import IMAGE_EXTENSIONS, STRUCTURE_IN_PROGRESS_STATUS, STRUCTURE_IN_PROGRESS_RANKING_LIST

User = get_user_model()

class CustomQuerySet(models.QuerySet):
    
    def filter_by_step(self, Type, step_id) -> _QS:
        l = []
        for o in self:
            if o.get_current_subproject_step and o.get_current_subproject_step.step.id == step_id:
                l.append(o)
                
        return Type.objects.filter(id__in=[o.id for o in l])


    def filter_by_steps_already_track(self, Type, step_id) -> _QS:
        l = []
        step = Step.objects.filter(id=step_id).first()
        for o in self:
            if o.check_step(step):
                l.append(o)
                
        return Type.objects.filter(id__in=[o.id for o in l])
    
    def get_actifs(self, projects_ids=[]):
        if projects_ids:
            return self.filter(projects__in=projects_ids).exclude(infrastructure_deleted=True)
        return self.exclude(infrastructure_deleted=True)

    def get_objects_by_general_filtre(self, request, attrs, *args, **kwargs):
        from process_manager.wave_filters import filter_subprojects, wave_scope
        if attrs:
            return self.filter(**attrs)
        queryset = self.filter()
        if request and request.user and request.user.is_authenticated:
            all_projects = request.GET.getlist('all_projects[]') or request.GET.getlist('all_projects') or request.POST.getlist('all_projects[]') or request.POST.getlist('all_projects')
            queryset = self.filter(projects__in=(
                    all_projects if type(all_projects) is list and len(all_projects) >= 2 else [request.session.get('project_id')]
                )
            )
        return filter_subprojects(queryset, wave_scope(request))  # filtre « Vagues » (wave / wave[])


# Create your models here.
class Subproject(BaseModel):
    location_subproject_realized = models.ForeignKey(AdministrativeLevel, null=True, blank=True, on_delete=models.CASCADE, related_name='location_subproject_realized', verbose_name=_("Subproject location"))
    cvd = models.ForeignKey(CVD, null=True, blank=True, on_delete=models.CASCADE, verbose_name=_("CVD"))
    # cvds = models.ManyToManyField(CVD, default=[], blank=True, related_name="cvds_subprojects", verbose_name=_("Beneficiaries CVD"))
    list_of_beneficiary_villages = models.ManyToManyField(AdministrativeLevel, default=[], blank=True, related_name="vilages_subprojects", verbose_name=_("Beneficiaries villages"))
    canton = models.ForeignKey(AdministrativeLevel, null=True, blank=True, on_delete=models.CASCADE, verbose_name=_("Canton")) #canton subprojects (rural track)
    list_of_villages_crossed_by_the_track_or_electrification = models.ManyToManyField(AdministrativeLevel, default=[], blank=True, related_name="cantonal_subprojects", verbose_name=_("List of villages where the runway or electrification crosses"))
    link_to_subproject = models.ForeignKey('Subproject', null=True, blank=True, on_delete=models.CASCADE, verbose_name=_("Linked to a sub-project"), related_name='linked_subprojects') #To link the subprojects that the cantons or CVD link to make
    
    number = models.IntegerField(null=True, blank=True, verbose_name=_("Number unique to each sub-project or infrastructure"))
    joint_subproject_number = models.IntegerField(null=True, blank=True, verbose_name=_("Subproject kit number"))
    intervention_unit = models.IntegerField(null=True, blank=True, verbose_name=_("Intervention unit"))
    facilitator_name = models.CharField(max_length=255, null=True, blank=True, verbose_name=_("Facilitator name"))
    wave = models.CharField(max_length=100, null=True, blank=True, verbose_name=_("Arbitrage wave"))
    lot = models.CharField(max_length=100, null=True, blank=True, verbose_name=_("Lot"))
    market_name = models.CharField(max_length=100, null=True, blank=True, verbose_name=_("Market name"))
    # Listes de référence (SubprojectSector, SubprojectType, SubprojectTypeDesignation, WorksType) : la colonne garde
    # le texte de la valeur (clé étrangère vers `name`, même colonne qu'avant) ; `<champ>_id` donne ce texte sans requête.
    subproject_sector = models.ForeignKey('SubprojectSector', to_field='name', db_column='subproject_sector', null=True, on_delete=models.PROTECT, related_name='subprojects', verbose_name=_("Subproject sector"))
    type_of_subproject = models.ForeignKey('SubprojectType', to_field='name', db_column='type_of_subproject', null=True, on_delete=models.PROTECT, related_name='subprojects', verbose_name=_("Type of structure"))
    subproject_type_designation = models.ForeignKey('SubprojectTypeDesignation', to_field='name', db_column='subproject_type_designation', default='Subproject', on_delete=models.PROTECT, related_name='subprojects', verbose_name=_("Subproject type designation (Subproject or Infrastructure)"))
    full_title_of_approved_subproject = models.TextField(max_length=255, verbose_name=_("Full title of approved sub-project (description)"))
    works_type = models.ForeignKey('WorksType', to_field='name', db_column='works_type', null=True, blank=True, on_delete=models.PROTECT, related_name='subprojects', verbose_name=_("Works type"))
    estimated_cost = models.FloatField(null=True, blank=True, verbose_name=_("Estimated cost"))
    exact_amount_spent = models.FloatField(null=True, blank=True, verbose_name=_("Exact amount spent on the sub-project"))
    level_of_achievement_donation_certificate = models.CharField(max_length=100, null=True, blank=True, verbose_name=_("Level of donation certificate"))
    approval_date_cora = models.DateField(null=True, blank=True, verbose_name=_("Approval date cora"))
    date_of_signature_of_contract_for_construction_supervisors = models.DateField(null=True, blank=True, verbose_name=_("Date signature contrat controleurs de travaux BTP (CT)"))
    amount_of_the_contract_for_construction_supervisors = models.FloatField(null=True, blank=True, verbose_name=_("Contract amount for construction supervisors BTP (CT)"))
    date_signature_contract_controllers_in_SES = models.DateField(null=True, blank=True, verbose_name=_("Date signed SES controllers contract (CSES)"))
    amount_of_the_controllers_contract_in_SES = models.FloatField(null=True, blank=True, verbose_name=_("Contract amount for SES controllers (CSES)"))
    convention = models.CharField(max_length=255, null=True, blank=True, verbose_name=_("Convention"))
    contract_number_of_work_companies = models.CharField(max_length=255, null=True, blank=True, verbose_name=_("Contract no. for work companies (ET)"))
    name_of_the_awarded_company_works_companies = models.CharField(max_length=255, null=True, blank=True, verbose_name=_("Name of company awarded work contract (ET)"))
    date_signature_contract_work_companies = models.DateField(null=True, blank=True, verbose_name=_("Date of signature of works contract (ET)"))
    contract_amount_work_companies = models.FloatField(null=True, blank=True, verbose_name=_("Contract amount for works companies (ET)"))
    name_of_company_awarded_efme = models.CharField(max_length=255, null=True, blank=True, verbose_name=_("Name of contractor entreprises de fourniture de mobiliers et equipements (EFME)"))
    date_signature_contract_efme = models.DateField(null=True, blank=True, verbose_name=_("Date signature contrat entreprises de fourniture de mobiliers et equipements (EFME)"))
    contract_companies_amount_for_efme = models.FloatField(null=True, blank=True, verbose_name=_("Contract amount Entreprises de fourniture de mobiliers et equipements (EFME)"))
    date_signature_contract_facilitator = models.DateField(null=True, blank=True, verbose_name=_("Date of signature of facilitator contract"))
    amount_of_the_facilitator_contract = models.FloatField(null=True, blank=True, verbose_name=_("Contract amount for facilitator"))
    launch_date_of_the_construction_site_in_the_village = models.DateField(null=True, blank=True, verbose_name=_("Date of start of work in the village (date of notification of service order)"))
    current_level_of_physical_realization_of_the_work = models.CharField(max_length=100, null=True, blank=True, verbose_name=_("Current level of physical realization of the work"))
    current_level_of_physical_realization_of_the_work_percent = models.FloatField(null=True, blank=True, verbose_name=_("Current level of physical realization of the work (percent)"))
    current_level_of_physical_realization_of_the_work_wording = models.CharField(max_length=100, null=True, blank=True, verbose_name=_("Current level of physical realization of the work (wording)"))
    length_of_the_track = models.FloatField(null=True, blank=True, verbose_name=_("Length of track (km)"))
    depth_of_drilling = models.FloatField(null=True, blank=True, verbose_name=_("Borehole depth (m)"))
    drilling_flow_rate = models.FloatField(null=True, blank=True, verbose_name=_("Borehole flow (m3)"))
    current_status_of_the_site = models.CharField(max_length=100, null=True, blank=True, verbose_name=_("Current site status (Work in progress, Work stopped, Work abandoned, Technical acceptance, Provisional acceptance, etc.)"))
    expected_duration_of_the_work = models.FloatField(null=True, blank=True, verbose_name=_("Estimated completion time (months)"))
    expected_end_date_of_the_contract = models.DateField(null=True, blank=True, verbose_name=_("Expected contract end date"))
    total_contract_amount_paid = models.FloatField(null=True, blank=True, verbose_name=_("Total amount of the pay contract (technical inspection + safeguard inspection + construction company + furniture company + facilitator)"))
    amount_of_the_care_and_maintenance_fund_expected_to_be_mobilized = models.FloatField(
        null=True, blank=True,
        # Nom auto = 64 c. > limite d'identifiant PostgreSQL (63) → db_column
        # explicite tronqué à 63 c. (fusion cdd + cosomis, base PostgreSQL).
        db_column="amount_of_the_care_and_maintenance_fund_expected_to_be_mobilize",
        verbose_name=_("Upkeep and maintenance fund (EMI) to be mobilized"))
    care_and_maintenance_amount_on_village_account = models.FloatField(null=True, blank=True, verbose_name=_("Amount of maintenance fund (EMI) mobilized and deposited in village account"))
    existence_of_maintenance_and_upkeep_plan_developed_by_community = models.BooleanField(null=True, blank=True, default=False, verbose_name=_("Existence of a maintenance and upkeep plan (EMI plan) drawn up by the community (if yes, put 1; if no, put 0)"))
    work_completion_date = models.DateField(null=True, blank=True, verbose_name=_("Work completion date"))
    amount_spent_on_completing_the_infrastructure = models.FloatField(null=True, blank=True, verbose_name=_("Amount spent on completing the infrastructure"))
    date_of_technical_acceptance_of_work_contracts = models.DateField(null=True, blank=True, verbose_name=_("Dates for technical acceptance of work contracts (BTP or FORAGE)"))
    technical_acceptance_date_for_efme_contracts = models.DateField(null=True, blank=True, verbose_name=_("Technical acceptance dates for furniture and equipment supply contracts"))
    date_of_provisional_acceptance_of_work_contracts = models.DateField(null=True, blank=True, verbose_name=_("Dates of provisional acceptance of work contracts (BTP or FORAGE)"))
    amount_spent_on_infrastructure_up_to_provisional_acceptance = models.FloatField(null=True, blank=True, verbose_name=_("Amount spent on infrastructure up to provisional acceptance"))
    provisional_acceptance_date_for_efme_contracts = models.DateField(null=True, blank=True, verbose_name=_("Provisional acceptance dates for furniture and equipment supply contracts"))
    official_handover_date_of_the_microproject_to_the_community = models.DateField(null=True, blank=True, verbose_name=_("Date of official handover of the microproject to the community"))
    official_handover_date_of_the_microproject_to_the_sector = models.DateField(null=True, blank=True, verbose_name=_("Date of official handover of the microproject to the sector"))
    date_of_final_acceptance_of_the_work = models.DateField(null=True, blank=True, verbose_name=_("Date of final acceptance of the work"))
    comments = models.TextField(null=True, blank=True, verbose_name=_("Comments"))
    
    target_female_beneficiaries = models.IntegerField(null=True, blank=True, verbose_name=_("Target female beneficiaries"))
    target_male_beneficiaries = models.IntegerField(null=True, blank=True, verbose_name=_("Target male beneficiaries"))
    target_youth_beneficiaries = models.IntegerField(null=True, blank=True, verbose_name=_("Target youth beneficiaries"))
    
    estimated_number_of_beneficiaries = models.IntegerField(null=True, blank=True, verbose_name=_("Estimated number of beneficiaries"))

    population = models.IntegerField(null=True, blank=True, verbose_name=_("Population"))
    direct_beneficiaries_men = models.IntegerField(null=True, blank=True, verbose_name=_("Direct beneficiaries men"))
    direct_beneficiaries_women = models.IntegerField(null=True, blank=True, verbose_name=_("Direct beneficiaries women"))
    indirect_beneficiaries_men = models.IntegerField(null=True, blank=True, verbose_name=_("Indirect beneficiaries men"))
    indirect_beneficiaries_women = models.IntegerField(null=True, blank=True, verbose_name=_("Indirect beneficiaries women"))

    component = models.ForeignKey('Component', null=True, on_delete=models.CASCADE, verbose_name=_("Component (Subcomponent)"))
    priorities = models.ManyToManyField('VillagePriority', default=[], blank=True, related_name='priorities_covered', verbose_name=_("Priorities"))
    priority = models.JSONField(blank=True, null=True, verbose_name=_('Priority'))
    
    latitude = models.FloatField(null=True, blank=True, verbose_name=_("Latitude"))
    longitude = models.FloatField(null=True, blank=True, verbose_name=_("Longitude"))

    projects = models.ManyToManyField('Project', default=[], blank=True, verbose_name=_("Projects")) #In Which projects that we finance the subproject
    financiers = models.ManyToManyField('Financier', default=[], blank=True, verbose_name=_("Financiers")) #Which Financiers finance this subproject (when its project is define, we don't need to specialize this attribute)

    #Whose choice this subproject?
    women_s_group = models.BooleanField(null=True, blank=True, verbose_name=_("Women's group"))
    youth_group = models.BooleanField(null=True, blank=True, verbose_name=_("Youth group"))
    breeders_farmers_group = models.BooleanField(null=True, blank=True, verbose_name=_("Breeders farmers group"))
    ethnic_minority_group = models.BooleanField(null=True, blank=True, verbose_name=_("Ethnic minority group"))
    refugee_and_internally_displaced_persons_group = models.BooleanField(null=True, blank=True, verbose_name=_("Refugee and internally displaced persons group"))

    has_latrine_blocs = models.BooleanField(null=True, blank=True, verbose_name=_("Latrine blocks?"))
    number_of_latrine_blocks = models.IntegerField(null=True, blank=True, verbose_name=_("Number of latrine blocks"))
    number_of_classrooms = models.IntegerField(null=True, blank=True, verbose_name=_("Number of classrooms"))
    has_fence = models.BooleanField(null=True, blank=True, verbose_name=_("Has a fence?"))
    storage_capacity = models.CharField(max_length=100, null=True, blank=True, verbose_name=_("Storage capacity"))
    extension_length = models.IntegerField(null=True, blank=True, verbose_name=_("Extension length (km)"))
    number_of_sections_of_track_developed = models.IntegerField(null=True, blank=True, verbose_name=_("Number of sections of track developed"))
    distance_covered_by_streetlights = models.IntegerField(null=True, blank=True, verbose_name=_("Distance covered by streetlights (km)"))
    number_of_streetlights = models.IntegerField(null=True, blank=True, verbose_name=_("Number of streetlights installed"))
    number_of_drinking_fountains = models.IntegerField(null=True, blank=True, verbose_name=_("Number of drinking fountains"))

    date_of_organization_of_the_social_audit = models.DateField(null=True, blank=True, verbose_name=_("Date of organization of the social audit"))
    number_of_participants_m_in_the_social_audit = models.IntegerField(null=True, blank=True, verbose_name=_("Number of participants (M) in the social audit"))
    number_of_participants_w_in_the_social_audit = models.IntegerField(null=True, blank=True, verbose_name=_("Number of participants (W) in the social audit"))
    number_of_participants_t_in_the_social_audit = models.IntegerField(null=True, blank=True, verbose_name=_("Number of participants (T) in the social audit"))
    
    infrastructure_changed = models.BooleanField(null=True, blank=True, verbose_name=_("Infrastructure changed?"))
    infrastructure_deleted = models.BooleanField(null=True, blank=True, verbose_name=_("Infrastructure will no longer be built?"))
    number_of_infrastructures = models.IntegerField(null=True, blank=True, verbose_name=_("Number of infrastructures"))

    objects = CustomQuerySet.as_manager()


    class Meta:
        unique_together = [['number', 'joint_subproject_number']]
    #     unique_together = [
    #         [
    #             'full_title_of_approved_subproject', 'location_subproject_realized', 
    #             'subproject_sector', 'type_of_subproject'
    #         ], 
    #         ['canton', 'full_title_of_approved_subproject'],
    #         ['number']
    #     ]

        

    def get_cantons_names(self):
        if self.location_subproject_realized:
            return self.location_subproject_realized.parent.name
        elif self.canton: 
            cantons = self.canton.name
            subprojects_link_objects = self.get_all_subprojects_linked()
            if subprojects_link_objects:
                cantons += "/"
            for i in range(len(subprojects_link_objects)):
                cantons += subprojects_link_objects[i].canton.name
                if i+1 < len(subprojects_link_objects):
                    cantons += "/"
            return cantons
        return None

    def get_canton(self):
        if self.location_subproject_realized:
            return self.location_subproject_realized.parent
        elif self.canton:
            return self.canton

        return None
    
    def get_village(self):
        if self.location_subproject_realized:
            return self.location_subproject_realized
        elif self.canton:
            a = AdministrativeLevel()
            a.name = "CCD"
            return a

        return None
    
    def get_villages(self):
        if self.location_subproject_realized:
            return self.location_subproject_realized.cvd.administrativelevel_set.get_queryset()
        elif self.canton:
            return self.list_of_villages_crossed_by_the_track_or_electrification.all()

        return []
    
    def get_villages_str(self):
        return ", ".join([o.name for o in self.get_villages()])

    def get_location(self):
        cantons_names = self.get_cantons_names()
        canton = self.get_canton()
        location = ""
        if canton:
            location = canton.parent.parent.parent.name + ", " + canton.parent.parent.name + ", " + canton.parent.name
        if cantons_names:
            location += ", " + cantons_names
        if self.location_subproject_realized:
            location += ", " + self.location_subproject_realized.name
        return location

    def get_location_commune(self):
        cantons_names = self.get_cantons_names()
        canton = self.get_canton()
        location = ""
        if canton:
            location = canton.parent.parent.parent.name + ", " + canton.parent.parent.name + ", " + canton.parent.name
        
        return location
    
    def get_location_subproject_realized(self):
        _location_subproject_realized = None
        if self.location_subproject_realized:
            _location_subproject_realized = self.location_subproject_realized
        elif self.cvd:
            _location_subproject_realized = self.cvd.headquarters_village
        elif self.canton:
            _location_subproject_realized = self.canton.children.first()
        elif self.list_of_beneficiary_villages.all().exists():
            _location_subproject_realized = self.list_of_beneficiary_villages.all().first()
        elif self.list_of_villages_crossed_by_the_track_or_electrification.all().exists():
            _location_subproject_realized = self.list_of_villages_crossed_by_the_track_or_electrification.all().first()
            
        return _location_subproject_realized

    def get_all_subprojects_linked(self):
        prefetched = self.__dict__.get('_prefetched_linked_subprojects')
        if prefetched is not None:
            return prefetched
        return self.linked_subprojects.get_queryset().get_actifs()

    @staticmethod
    def location_prefetches(location_depth=4, canton_depth=3):
        """prefetch_related() lookups of the site of subprojects (village, or canton
        for cantonal ones) and of its parents (up to the region with the default
        depths), loading only their name and parent: tables show these names."""
        lookups = []
        for field, depth in (('location_subproject_realized', location_depth), ('canton', canton_depth)):
            for i in range(depth + 1):
                lookups.append(Prefetch(
                    '__'.join([field] + ['parent'] * i),
                    queryset=AdministrativeLevel.objects.only('id', 'name', 'parent')
                ))
        return lookups

    @classmethod
    def prefetch_display_data(cls, subprojects):
        """For a list of subprojects shown in a table: loads their linked
        subprojects (get_all_subprojects_linked) and their current step and level
        (get_current_subproject_step_and_level and its _without_percent and _object
        variants) in three queries, instead of up to
        five queries per subproject. Same rows and order as these methods."""
        subprojects = [subproject for subproject in subprojects if subproject.pk]
        ids = [subproject.pk for subproject in subprojects]
        if not ids:
            return

        # The history JSON fields aren't read here and are costly to decode.
        history_fields = ('create_by_user', 'update_by_user', 'delete_by_user', 'users_involved')
        label_fields = ('id', 'wording', 'percent', 'ranking', 'begin', 'created_date')

        linked_by_subproject = {}
        for linked in cls.objects.filter(link_to_subproject_id__in=ids).get_actifs().defer(*history_fields).prefetch_related('canton'):
            linked_by_subproject.setdefault(linked.link_to_subproject_id, []).append(linked)

        # The first step of get_subproject_steps() of each subproject.
        current_steps = {
            step.subproject_id: step
            for step in SubprojectStep.objects.filter(subproject_id__in=ids).only('subproject_id', *label_fields)
            .order_by('subproject_id', '-begin', '-created_date', '-ranking').distinct('subproject_id')
        }
        levels_by_step = {}
        for level in Level.objects.filter(subproject_step_id__in=[step.pk for step in current_steps.values()]).only(
            'subproject_step_id', *label_fields
        ).order_by('subproject_step_id', '-begin', '-ranking', '-created_date', '-id'):
            levels_by_step.setdefault(level.subproject_step_id, []).append(level)

        for subproject in subprojects:
            # A queryset already evaluated: .filter() on it still queries.
            linked = subproject.linked_subprojects.get_queryset().get_actifs()
            linked._result_cache = linked_by_subproject.get(subproject.pk, [])
            linked._prefetch_done = True
            subproject._prefetched_linked_subprojects = linked

            step = current_steps.get(subproject.pk)
            subproject._prefetched_current_step = subproject._current_step_data(
                step, levels_by_step.get(step.pk, []) if step else []
            )
    
    @property
    def has_subprojects_linked(self):
        if self.get_all_subprojects_linked():
            return True
        return False
    
    def get_infrastructures_linked(self):
        return self.get_all_subprojects_linked().filter(subproject_type_designation="Infrastructure")
    
    def get_subprojects_linked(self):
        return self.get_all_subprojects_linked().filter(subproject_type_designation="Subproject")
    
    def get_estimated_cost(self):
        all_subprojects_linked = self.get_all_subprojects_linked()
        return (
            (self.estimated_cost if self.estimated_cost else 0) + \
            sum([o.estimated_cost for o in all_subprojects_linked if o.estimated_cost])
        )

    def get_estimated_cost_str(self):
        locale.setlocale( locale.LC_ALL, '' )
        estimated_cost_str = ""
        estimated_cost_str += locale.currency(self.estimated_cost if self.estimated_cost else 0, grouping=True).__str__()
        subproject_link_objects = self.get_all_subprojects_linked()
        if subproject_link_objects:
            for o in subproject_link_objects:
                if o.estimated_cost:
                    estimated_cost_str += " + " + locale.currency(o.estimated_cost, grouping=True).__str__()
            return (locale.currency(self.get_estimated_cost(), grouping=True).__str__() + f' ({estimated_cost_str})').replace("$", "")
        
        return estimated_cost_str.replace("$", "")

    def get_files(self, include_children=False):
        if include_children:
            subproject_ids = list(self.get_all_subprojects_linked().values_list('id', flat=True)) + [self.id]
            return SubprojectFile.objects.filter(subproject__id__in=subproject_ids).order_by("-date_taken")
        return self.subprojectfile_set.get_queryset().filter().order_by("-date_taken")
    
    def get_all_images(self, order=False):
        query = Q()

        for ext in IMAGE_EXTENSIONS:
            query |= Q(url__icontains=ext)

        if order:
            return sorted(self.subprojectfile_set.get_queryset().filter(file_type__icontains="image").filter(query), key=lambda o: o.order).order_by("-principal")
        return self.subprojectfile_set.get_queryset().filter(file_type__icontains="image").filter(query).order_by("-principal")

    def get_all_exclude_images(self, order=False):
        query = Q()

        for ext in IMAGE_EXTENSIONS:
            query |= Q(url__icontains=ext)

        if order:
            return sorted(self.subprojectfile_set.get_queryset().exclude(file_type__icontains="image").exclude(query), key=lambda o: o.order)
        return self.subprojectfile_set.get_queryset().exclude(file_type__icontains="image").exclude(query)
    
    def get_principal_image(self):
        for img in self.get_all_images():
            if img.principal:
                return img
        return None

    @property
    def get_all_projects(self):
        return self.projects.all()

    @property
    def get_all_financiers(self):
        return self.financiers.all()
    
    def get_projects_ids(self):
        return [o.id for o in self.projects.all()]
    
    @property
    def get_facilitator(self):
        _location_subproject_realized = self.get_location_subproject_realized()
        
        if _location_subproject_realized:
            return _location_subproject_realized.get_facilitator(self.get_projects_ids())

        return None
    
    @property
    def get_technical_facilitator(self):
        _location_subproject_realized = self.get_location_subproject_realized()
        
        if _location_subproject_realized:
            return _location_subproject_realized.get_facilitator(self.get_projects_ids(), is_technical_facilitator=True)

        return None

    @property
    def get_facilitator_name(self):
        facilitator = self.get_facilitator
        if facilitator:
            return f"{facilitator.name} ({facilitator.email}, {facilitator.phone})"
        
        if self.facilitator_name:
            return self.facilitator_name
        
        return None

    @property
    def get_technical_facilitator_name(self):
        facilitator = self.get_technical_facilitator
        if facilitator:
            return f"{facilitator.name} ({facilitator.email}, {facilitator.phone})"
        
        return None
    
    def get_subproject_steps(self, order=True):
        if order:
            return self.subprojectstep_set.get_queryset().order_by("-begin", "-created_date", "-ranking")
            #sorted(self.subprojectstep_set.get_queryset(), key=lambda o: o.begin, reverse=True) #self.subprojectstep_set.get_queryset().order_by("-ranking") #
        return self.subprojectstep_set.get_queryset()
    
    @property
    def get_current_subproject_step(self):
        return self.get_subproject_steps().first()
    
    @property
    def get_current_subproject_step_and_level(self):
        if '_prefetched_current_step' in self.__dict__:  # see prefetch_display_data()
            return self._prefetched_current_step['label']
        step = self.get_current_subproject_step
        if step and (step.wording in STRUCTURE_IN_PROGRESS_STATUS or (step.ranking in STRUCTURE_IN_PROGRESS_RANKING_LIST)):
            level = step.get_levels().first()
            if level:
                return level.__str__()
        if step:
            return step.__str__()
        return self._physical_realization_status()

    def _current_step_data(self, step, levels):
        """get_current_subproject_step_and_level and its _without_percent and
        _object variants, from the current step and its levels already loaded
        (in the order of SubprojectStep.get_levels())."""
        level = None
        if step and (step.wording in STRUCTURE_IN_PROGRESS_STATUS or (step.ranking in STRUCTURE_IN_PROGRESS_RANKING_LIST)):
            level = levels[0] if levels else None
        if level:
            return {'object': level, 'label': level.__str__(), 'wording': level.wording}
        if step:
            return {'object': step, 'label': step.label_from_levels(levels), 'wording': step.wording}
        status = self._physical_realization_status()
        return {'object': None, 'label': status, 'wording': status}

    def _physical_realization_status(self):
        if self.current_level_of_physical_realization_of_the_work:
            if not self.current_level_of_physical_realization_of_the_work.replace('.','',1).replace(',','',1).isdigit():
                return self.current_level_of_physical_realization_of_the_work
            _status = float(self.current_level_of_physical_realization_of_the_work)
            if _status > 0 and _status < 100:
                return _("In progress")
            elif _status >= 100:
                return _("Completed")

        return None
    
    @property
    def get_current_subproject_step_and_level_without_percent(self):
        if '_prefetched_current_step' in self.__dict__:  # see prefetch_display_data()
            return self._prefetched_current_step['wording']
        step = self.get_current_subproject_step
        if step and (step.wording in STRUCTURE_IN_PROGRESS_STATUS or (step.ranking in STRUCTURE_IN_PROGRESS_RANKING_LIST)):
            level = step.get_levels().first()
            if level:
                return level.wording
        if step:
            return step.wording
        if self.current_level_of_physical_realization_of_the_work:
            if not self.current_level_of_physical_realization_of_the_work.replace('.','',1).replace(',','',1).isdigit():
                return self.current_level_of_physical_realization_of_the_work
            _status = float(self.current_level_of_physical_realization_of_the_work)
            if _status > 0 and _status < 100:
                return _("In progress")
            elif _status >= 100:
                return _("Completed")

        return None
    
    @property
    def get_current_subproject_step_and_level_with_percent(self):
        step = self.get_current_subproject_step
        if step and (step.wording in STRUCTURE_IN_PROGRESS_STATUS or (step.ranking in STRUCTURE_IN_PROGRESS_RANKING_LIST)):
            level = step.get_levels().first()
            if level:
                return level.__str__()
        if step:
            return step.__str__()
        if self.current_level_of_physical_realization_of_the_work:
            if not self.current_level_of_physical_realization_of_the_work.replace('.','',1).replace(',','',1).isdigit():
                return self.current_level_of_physical_realization_of_the_work
            _status = float(self.current_level_of_physical_realization_of_the_work)
            if _status > 0 and _status < 100:
                return _("In progress") + f" {_status}%"
            elif _status >= 100:
                return _("Completed") + f" {_status}%"

        return None
    
    @property
    def get_current_subproject_step_and_level_object(self):
        if '_prefetched_current_step' in self.__dict__:  # see prefetch_display_data()
            return self._prefetched_current_step['object']
        step = self.get_current_subproject_step
        if step and (step.wording in STRUCTURE_IN_PROGRESS_STATUS or (step.ranking in STRUCTURE_IN_PROGRESS_RANKING_LIST)):
            level = step.get_levels().first()
            if level:
                return level
        if step:
            return step
        return None
    
    @property
    def get_current_level_object(self):
        in_progress_steps = self.subprojectstep_set.get_queryset().filter(Q(wording__in=STRUCTURE_IN_PROGRESS_STATUS) | Q(ranking__in=STRUCTURE_IN_PROGRESS_RANKING_LIST)).order_by("-begin", "-created_date", "-ranking")
        
        for step in in_progress_steps:
            level = step.get_levels().first()
            
            if level:
                return level
        return None
    
    def check_step(self, step):
        if not step:
            return False
        
        for s in self.subprojectstep_set.get_queryset():
            if s.wording == step.wording:
                return s
        return None
    
    def get_nearest_step_or_level_with_percent_from_step(self, step):
        
        for s in self.subprojectstep_set.get_queryset().filter(begin__isnull=False).filter(Q(begin__lte=step.begin) | Q(wording__in=STRUCTURE_IN_PROGRESS_STATUS) | Q(ranking__in=STRUCTURE_IN_PROGRESS_RANKING_LIST)).order_by("-begin", "-created_date", "-ranking"):
            
            if s.percent and not (s.wording in STRUCTURE_IN_PROGRESS_STATUS or (s.ranking in STRUCTURE_IN_PROGRESS_RANKING_LIST)) and s.begin and step.begin and s.begin <= step.begin:
                return s
            elif (s.wording in STRUCTURE_IN_PROGRESS_STATUS or (s.ranking in STRUCTURE_IN_PROGRESS_RANKING_LIST)) and step.begin:
                levels = s.get_levels().exclude(Q(percent__isnull=True) | Q(percent=0)).order_by("-begin", "-ranking", "-created_date")
                for l in levels:
                    if l.percent and l.begin and l.begin <= step.begin:
                        return l
                    
        return None
    
    @property
    def get_longitude(self):
        if self.longitude:
            return self.longitude
        liste = []
        if self.link_to_subproject:
            if self.link_to_subproject.longitude:
                return self.link_to_subproject.longitude
            liste.extend(
                list(self.link_to_subproject.get_all_subprojects_linked().values_list('longitude', flat=True))
            )
        else:
            liste.extend(
                list(self.get_all_subprojects_linked().values_list('longitude', flat=True))
            )
        if liste:
            return liste[0]
        
        if self.location_subproject_realized and self.location_subproject_realized.longitude:
            return self.location_subproject_realized.longitude
        
        return self.longitude
    
    @property
    def get_latitude(self):
        if self.latitude:
            return self.latitude
        liste = []
        if self.link_to_subproject:
            if self.link_to_subproject.latitude:
                return self.link_to_subproject.latitude
            liste.extend(
                list(self.link_to_subproject.get_all_subprojects_linked().values_list('latitude', flat=True))
            )
        else:
            liste.extend(
                list(self.get_all_subprojects_linked().values_list('latitude', flat=True))
            )
        if liste:
            return liste[0]
        
        if self.location_subproject_realized and self.location_subproject_realized.latitude:
            return self.location_subproject_realized.latitude
        
        return self.latitude

    @property
    def is_delayed_update(self, weeks=2):
        current_subproject_step_and_level_object = self.get_current_subproject_step_and_level_object
        step_date = None
        if current_subproject_step_and_level_object:
            if (
                (
                    current_subproject_step_and_level_object.__class__.__name__.lower() == "SubprojectStep".lower() and 
                    (
                        current_subproject_step_and_level_object.wording in STRUCTURE_IN_PROGRESS_STATUS or 
                        current_subproject_step_and_level_object.ranking in STRUCTURE_IN_PROGRESS_RANKING_LIST
                    )
                )
                or
                (
                    current_subproject_step_and_level_object.__class__.__name__.lower() == "Level".lower()
                )
            ):
                step_date = current_subproject_step_and_level_object.begin
                if step_date:
                    today = date.today()
                    if today - step_date >= timedelta(weeks=weeks):
                        return True
        return False

    def __str__(self):
        return self.full_title_of_approved_subproject

class _Step(BaseModel):
    wording = models.CharField(max_length=200, verbose_name=_("Wording"))
    percent = CustomerFloatRangeField(null=True, blank=True, verbose_name=_("Percent"), min_value=0, max_value=100)
    description = models.TextField(null=True, blank=True, verbose_name=_("Description"))
    ranking = models.FloatField(default=0, verbose_name=_("Ranking"))
    amount_spent_at_this_step = models.FloatField(null=True, blank=True, verbose_name=_("Amount spent at this stage"))
    total_amount_spent = models.FloatField(null=True, blank=True, verbose_name=_("Total amount spent"))

    class Meta:
        abstract = True

    def __str__(self):
        return f'{self.wording}' + (' '+str(self.percent)+'%' if self.percent else '')
    
class Step(_Step):
    has_levels = models.BooleanField(default=False, verbose_name=_("Has levels"))
    color = models.CharField(max_length=100, null=True, blank=True, verbose_name=_("Color (hexadecimal)"))
    next_steps = models.ManyToManyField('self', blank=True, symmetrical=False, related_name='previous_steps', verbose_name=_("Next steps"))
    
    class Meta:
        unique_together = ['ranking']


class SubprojectStep(_Step):
    subproject = models.ForeignKey(Subproject, on_delete=models.CASCADE, verbose_name=_("Subproject"))
    step = models.ForeignKey(Step, on_delete=models.CASCADE, verbose_name=_("Step"))
    begin = models.DateField(verbose_name=_("Begin"))
    end = models.DateField(null=True, blank=True, verbose_name=_("End"))
    
    def get_levels(self, order=True):
        if order:
            return self.level_set.get_queryset().order_by("-begin", "-ranking", "-created_date", "-id")
            #sorted(self.level_set.get_queryset(), key=lambda o: o.begin, reverse=True)
        return self.level_set.get_queryset()
    
    def check_step(self, wording):
        for l in self.level_set.get_queryset():
            if l.wording == wording:
                return True
        return False
    
    def get_files(self):
        if (self.wording in STRUCTURE_IN_PROGRESS_STATUS or (self.ranking in STRUCTURE_IN_PROGRESS_RANKING_LIST)):
            return SubprojectFile.objects.filter(
                Q(subproject_level__subproject_step__id=self.id) | Q(subproject_step__id=self.id)
            ).order_by("-date_taken")
        return self.subprojectfile_set.get_queryset().filter().order_by("-date_taken")
    
    def get_images(self):
        query = Q()

        for ext in IMAGE_EXTENSIONS:
            query |= Q(url__icontains=ext)

        if (self.wording in STRUCTURE_IN_PROGRESS_STATUS or (self.ranking in STRUCTURE_IN_PROGRESS_RANKING_LIST)):
            return SubprojectFile.objects.filter(
                Q(subproject_level__subproject_step__id=self.id) | Q(subproject_step__id=self.id),
                file_type__icontains="image"
            ).filter(query).order_by("-date_taken")
        return self.subprojectfile_set.get_queryset().filter(file_type__icontains="image").filter(query).order_by("-date_taken")

    def get_exclude_images(self):
        query = Q()

        for ext in IMAGE_EXTENSIONS:
            query |= Q(url__icontains=ext)

        if (self.wording in STRUCTURE_IN_PROGRESS_STATUS or (self.ranking in STRUCTURE_IN_PROGRESS_RANKING_LIST)):
            return SubprojectFile.objects.filter(
                Q(subproject_level__subproject_step__id=self.id) | Q(subproject_step__id=self.id)
            ).exclude(
                file_type__icontains="image"
            ).exclude(query).order_by("-date_taken")
        return self.subprojectfile_set.get_queryset().exclude(file_type__icontains="image").exclude(query).order_by("-date_taken")
    
    def get_last_image(self):
        return self.get_images().last()

    def get_last_exclude_image(self):
        return self.get_exclude_images().last()
        
    
    def __str__(self):
        return self.label_from_levels(self.get_levels())

    def label_from_levels(self, levels):
        """The step and its highest percent among `levels` (its levels)."""
        percent = self.percent
        for level in levels:
            if (level.percent and not percent) or (level.percent and percent and level.percent > percent):
                percent = level.percent
        return f'{self.wording}' + (' '+str(percent)+'%' if percent else '')

class Level(_Step):
    subproject_step = models.ForeignKey(SubprojectStep, on_delete=models.CASCADE, verbose_name=_("Step"))
    percent = CustomerFloatRangeField(verbose_name=_("Percent"), min_value=0, max_value=100)
    begin = models.DateField(verbose_name=_("Begin"))
    end = models.DateField(null=True, blank=True, verbose_name=_("End"))
    
    def get_files(self):
        return self.subprojectfile_set.get_queryset().filter().order_by("-date_taken")
    
    def get_images(self):
        query = Q()

        for ext in IMAGE_EXTENSIONS:
            query |= Q(url__icontains=ext)

        return self.subprojectfile_set.get_queryset().filter(file_type__icontains="image").filter(query).order_by("-date_taken")

    def get_exclude_images(self):
        query = Q()

        for ext in IMAGE_EXTENSIONS:
            query |= Q(url__icontains=ext)
            
        return self.subprojectfile_set.get_queryset().exclude(file_type__icontains="image").exclude(query).order_by("-date_taken")
    
    def get_last_image(self):
        return self.get_images().last()

    def get_last_exclude_image(self):
        return self.get_exclude_images().last()


class VulnerableGroup(BaseModel):
    name = models.CharField(max_length=255)
    description = models.TextField()
    administrative_level = models.ForeignKey(AdministrativeLevel, null=False, on_delete=models.CASCADE)

    def __str__(self):
        return self.name



class VillageObstacle(BaseModel):
    administrative_level = models.ForeignKey(AdministrativeLevel, on_delete=models.CASCADE)
    focus_group = models.CharField(max_length=255)
    description = models.TextField()
    meeting = models.ForeignKey('VillageMeeting', on_delete=models.CASCADE)
    ranking = models.IntegerField(default=0)

    def __str__(self):
        return self.description


class VillageGoal(BaseModel):
    administrative_level = models.ForeignKey(AdministrativeLevel, on_delete=models.CASCADE)
    focus_group = models.CharField(max_length=255)
    description = models.TextField()
    meeting = models.ForeignKey('VillageMeeting', on_delete=models.CASCADE)
    ranking = models.IntegerField(default=0)

    def __str__(self):
        return self.description


class VillagePriority(BaseModel):
    administrative_level = models.ForeignKey(AdministrativeLevel, on_delete=models.CASCADE)
    component = models.ForeignKey('Component', null=True, on_delete=models.CASCADE)
    name = models.CharField(max_length=255)
    proposed_men = models.IntegerField(null=True, blank=True)
    proposed_women = models.IntegerField(null=True, blank=True)
    estimated_cost = models.FloatField(null=True, blank=True)
    estimated_beneficiaries = models.IntegerField(null=True, blank=True)
    climate_changing_contribution = models.TextField(null=True, blank=True)
    eligibility = models.BooleanField(blank=True, null=True)
    sector = models.CharField(max_length=255, null=True, blank=True)
    parent = models.ForeignKey('VillagePriority', null=True, blank=True, on_delete=models.CASCADE)
    meeting = models.ForeignKey('VillageMeeting', on_delete=models.CASCADE)
    ranking = models.IntegerField(default=0)

    def __str__(self):
        return self.name


class TypeMain(BaseModel):
    village_priority = models.ForeignKey(VillagePriority, on_delete=models.CASCADE)
    name = models.CharField(max_length=255)
    value = models.CharField(max_length=255)

    def __str__(self):
        return "{} : {}".format(self.name, self.value)


class VillageMeeting(BaseModel):
    description = models.TextField()
    date_conducted = models.DateTimeField()
    administrative_level = models.ForeignKey(AdministrativeLevel, on_delete=models.CASCADE)
    type = models.CharField(max_length=255)
    ranking = models.IntegerField(default=0)

    def __str__(self):
        return self.description


class CategoryIDA(ExternalIdMixin, SoftDeleteMixin, BaseModel):
    project = models.ForeignKey('Project', null=True, blank=True, on_delete=models.CASCADE, verbose_name=_("IDA Project"))
    name = models.CharField(max_length=255, verbose_name=_("Name"))
    description = models.TextField(null=True, blank=True, verbose_name=_("Description"))
    target = models.TextField(null=True, blank=True, verbose_name=_("Target(s)"))

    class Meta(object):
        app_label = 'subprojects'
        db_table = 'subprojects_category_ida'
        verbose_name = _("IDA category")
        verbose_name_plural = _("IDA categories")
        base_manager_name = 'objects'

    def __str__(self):
        return self.name

    @property
    def effective_amount(self):
        """Sum of the effective_amount of the "Component"-level Components directly attached to this category."""
        return sum(
            (component.effective_amount or 0)
            for component in self.component_set.filter(parent__isnull=True)
        )

    @property
    def justified_amount(self):
        from financial.models.planning import Activity
        return sum((activity.justified_amount or 0) for activity in Activity.objects.filter(component__category=self))

    @property
    def available_amount(self):
        """Budgeted (effective_amount) minus justified - see CLAUDE.md aggregation note:
        "disbursed" has no direct meaning at category level, so this is justified-vs-budgeted."""
        return (self.effective_amount or 0) - self.justified_amount


class Component(ExternalIdMixin, BaseModel):
    category = models.ForeignKey('CategoryIDA', null=True, blank=True, on_delete=models.SET_NULL, verbose_name=_("IDA category"))
    project = models.ForeignKey('Project', null=True, blank=True, on_delete=models.CASCADE, verbose_name=_("IDA Project"))
    fundings = models.ManyToManyField('financial.Funding', blank=True, verbose_name=_("Credits/Grants"))
    name = models.CharField(max_length=255)
    parent = models.ForeignKey('Component', null=True, blank=True, on_delete=models.CASCADE)
    description = models.TextField(null=True, blank=True)
    amount = models.FloatField(null=True, blank=True, verbose_name=_("Own amount"))
    target = models.TextField(null=True, blank=True, verbose_name=_("Target(s)"))

    def __str__(self):
        return self.name

    @property
    def descendant_ids(self):
        """Ids de tous les descendants (récursif), self exclu."""
        out = []
        for child in self.component_set.all():
            out.append(child.id)
            out.extend(child.descendant_ids)
        return out

    @property
    def self_and_descendant_ids(self):
        """Ids de ce composant + tous ses descendants : un filtre sur
        « Composante 1.2 » couvre alors aussi « 1.2a » et « 1.2b »."""
        return [self.id] + self.descendant_ids

    @classmethod
    def expand_ids(cls, ids):
        """Une liste d'ids -> ces ids + tous leurs descendants (itératif)."""
        if not isinstance(ids, (list, tuple, set)):
            ids = [ids]
        base = {int(i) for i in ids if str(i).strip().lstrip('-').isdigit()}
        seen, frontier = set(base), list(base)
        while frontier:
            children = list(cls.objects.filter(parent_id__in=frontier)
                            .values_list('id', flat=True))
            frontier = [c for c in children if c not in seen]
            seen.update(frontier)
        return list(seen)

    @classmethod
    def expand_names(cls, names):
        """Une liste de noms -> ids de ces composants + descendants."""
        names = [n for n in names if n]
        if not names:
            return []
        root_ids = list(cls.objects.filter(name__in=names)
                        .values_list('id', flat=True))
        return cls.expand_ids(root_ids)

    @property
    def effective_amount(self):
        """Own amount if set, otherwise the sum of the effective_amount of its children (never both)."""
        if self.amount is not None:
            return self.amount
        return sum(
            (child.effective_amount or 0)
            for child in self.component_set.all()
        )

    @property
    def funding_labels(self):
        """A Composante/Sous-composante can now be linked to several Crédits &
        Dons (§ Composantes-CréditDon / Sous-composantes-CréditDon) - joined for
        display wherever a single "funding" used to be shown."""
        return ', '.join(f.label for f in self.fundings.all())


class SubprojectFile(BaseModel):
    subproject = models.ForeignKey(Subproject, null=True, blank=True, on_delete=models.CASCADE)
    subproject_step = models.ForeignKey(SubprojectStep, null=True, blank=True, on_delete=models.CASCADE)
    subproject_level = models.ForeignKey(Level, null=True, blank=True, on_delete=models.CASCADE)
    name = models.CharField(max_length=255)
    url = models.CharField(max_length=255)
    order = models.IntegerField(default=0)
    principal = models.BooleanField(default=False)
    special = models.BooleanField(default=False)
    date_taken = models.DateField()
    file_type = models.CharField(max_length=100, default="image")
    description = models.TextField(null=True, blank=True)
    validated = models.BooleanField(null=True, blank=True)
    review = models.BooleanField(default=False)
    user = models.ForeignKey(User, null=True, blank=True, on_delete=models.SET_NULL, related_name="user_files")
    facilitator_id = models.IntegerField(null=True, blank=True)

    @property
    def comments(self):
        return self.filecomment_set.get_queryset()


class FileComment(BaseModel):
    file = models.ForeignKey(SubprojectFile, on_delete=models.CASCADE)
    comment = models.TextField(verbose_name=_("Comment"))
    type = models.CharField(max_length=25, default="comment")
    comment_read = models.BooleanField(default=False)
    user = models.ForeignKey(User, null=True, blank=True, on_delete=models.SET_NULL, related_name="file_comments")


class Financier(BaseModel):
    name = models.CharField(max_length=255)
    description = models.TextField()

    def __str__(self):
        return self.name
    

class Project(ExternalIdMixin, BaseModel):
    class Status(models.TextChoices):
        ACTIVE = 'ACTIVE', _('Active')
        SUSPENDED = 'SUSPENDED', _('Suspended')
        ABANDONED = 'ABANDONED', _('Abandoned')
        CLOSED = 'CLOSED', _('Closed')

    name = models.CharField(max_length=255, unique=True)
    description = models.TextField()
    parent = models.ForeignKey('Project', null=True, blank=True, on_delete=models.CASCADE)
    financiers = models.ManyToManyField('Financier', default=[], blank=True, related_name="financiers_projects")

    administrative_levels = models.ManyToManyField(AdministrativeLevel, default=[], blank=True, verbose_name=_("Administrative Levels"), related_name="administrative_levels_projects")
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.ACTIVE, verbose_name=_("Status"))

    class Meta:
        # Fusion cdd + cosomis : le concept Project est porté par la table
        # survivante `process_manager_project` (§4.3/§4.5). Ce modèle la lit et
        # l'écrit ; les tables M2M `subprojects_project_*` restent gérées ici.
        db_table = 'process_manager_project'

    def __str__(self):
        return self.name

    @property
    def get_all_financiers(self):
        return self.financiers.all()

    @property
    def total_amount(self):
        """Sum of the initial_amount of all related Funding (Credit + Grant) records."""
        return sum((funding.initial_amount or 0) for funding in self.funding_set.all())
    
    def build_the_tree_structure(self):
        """
        Construit l'arborescence complète (ascendants + descendants)
        en partant de ce projet.
        Retourne une liste ordonnée de projets.
        """
        visited = set()

        # --- 1. Remonter jusqu'au parent racine ---
        root = self
        while root.parent:
            root = root.parent

        result = []

        # --- 2. Descente récursive depuis la racine ---
        def dfs(project):
            if project.id in visited:
                return
            visited.add(project.id)
            result.append(project)

            # On explore tous les enfants (ordre alphabétique si besoin)
            for child in project.project_set.all().order_by("name"):
                dfs(child)

        dfs(root)

        # --- 3. Garder seulement les projets liés à self ---
        # on coupe la liste à partir de self, et on garde descendants
        if self in result:
            start_index = result.index(self)
            return result[:start_index+1] + [
                p for p in result[start_index+1:]
                if p.parent and (p.parent == self or p.parent in result[:start_index+1])
            ]
        return result


class Cycle(BaseModel):
    name = models.CharField(max_length=255)
    description = models.TextField()
    project = models.ForeignKey("Project", on_delete=models.CASCADE)
    order = models.IntegerField(default=1)
    
    administrative_levels = models.ManyToManyField(AdministrativeLevel, default=[], blank=True, verbose_name=_("Administrative Levels"), related_name="administrative_levels_cycles")

    class Meta:
        unique_together = ['project', 'order']

    def __str__(self):
        return self.name


class SubprojectReferenceValue(BaseModel):
    """Valeur d'une liste de référence des sous-projets. `name` est le texte rangé sur le sous-projet (clé étrangère
    `to_field='name'`, dans la colonne d'origine) : requêtes, exports, SQL et API du mobile lisent le même texte
    qu'avant. Renommer une valeur renomme aussi celle des sous-projets qui la portent ; une valeur utilisée ne peut
    pas être supprimée (PROTECT)."""
    # champ du sous-projet qui porte la valeur (défini par chaque liste)
    subproject_field = None

    name = models.CharField(max_length=255, unique=True, verbose_name=_("Name"))

    class Meta:
        abstract = True
        ordering = ['name']

    def __str__(self):
        return self.name

    def save(self, *args, **kwargs):
        from django.db import transaction

        old_name = type(self).objects.filter(pk=self.pk).values_list('name', flat=True).first() if self.pk else None
        with transaction.atomic():
            result = super().save(*args, **kwargs)
            if old_name is not None and old_name != self.name:
                # contrainte de clé étrangère différée : vérifiée à la fin de la transaction
                Subproject.objects.filter(**{f'{self.subproject_field}_id': old_name}).update(**{f'{self.subproject_field}_id': self.name})
        return result

    @classmethod
    def choices(cls, empty=True):
        """[(valeur, valeur)] pour les listes déroulantes, dans l'ordre alphabétique."""
        values = [(name, name) for name in cls.objects.order_by('name').values_list('name', flat=True)]
        return [('', '')] + values if empty else values

    @classmethod
    def ensure(cls, value):
        """Valeur importée (fichier Excel) : texte nettoyé, ajouté à la liste s'il n'y est pas ; None si vide."""
        value = (str(value).strip() if value is not None else '')
        if not value:
            return None
        cls.objects.get_or_create(name=value)
        return value


class SubprojectSector(SubprojectReferenceValue):
    """Secteur des sous-projets (`Subproject.subproject_sector`)."""
    subproject_field = 'subproject_sector'

    name_fr = models.CharField(max_length=255, null=True, blank=True)
    color = models.CharField(max_length=50, null=True, blank=True, verbose_name=_("Color"))

    class Meta(SubprojectReferenceValue.Meta):
        verbose_name = _("Subproject sector")
        verbose_name_plural = _("Subproject sectors")

    def save(self, *args, **kwargs):
        result = super().save(*args, **kwargs)
        clear_color_cache()
        return result

    @classmethod
    def color_map(cls):
        """{secteur: couleur} lu en base (cartes, graphiques)."""
        return dict(cls.objects.exclude(color__isnull=True).exclude(color='').values_list('name', 'color'))


class SubprojectTypeRegroup(BaseModel):
    """Regroupement de types d'ouvrage semblables (ex. « Clôture » pour toutes les clôtures)."""
    name = models.CharField(max_length=255, unique=True, verbose_name=_("Name"))

    class Meta:
        ordering = ['name']
        verbose_name = _("Type of structure grouping")
        verbose_name_plural = _("Type of structure groupings")

    def __str__(self):
        return self.name


class SubprojectType(SubprojectReferenceValue):
    """Type d'ouvrage (`Subproject.type_of_subproject`)."""
    subproject_field = 'type_of_subproject'

    name_fr = models.CharField(max_length=255, null=True, blank=True)
    color = models.CharField(max_length=50, null=True, blank=True, verbose_name=_("Color"))
    sector = models.ForeignKey('SubprojectSector', null=True, blank=True, on_delete=models.SET_NULL, verbose_name=_("Subproject sector"))
    beneficiary_sector = models.ForeignKey('SubprojectSector', null=True, blank=True, on_delete=models.SET_NULL, related_name='beneficiary_subproject_types', verbose_name=_("Beneficiary sector"))
    regroup = models.ForeignKey('SubprojectTypeRegroup', null=True, blank=True, on_delete=models.SET_NULL, related_name='subproject_types', verbose_name=_("Grouping"))
    donation_certificate = models.BooleanField(null=True, blank=True, verbose_name=_("Donation certificate"))
    estimated_cost = models.FloatField(null=True, blank=True, verbose_name=_("Estimated cost"))
    unit = models.CharField(max_length=255, null=True, blank=True, verbose_name=_("Unit"))
    # anciens noms (séparés par « ; ») des types fusionnés dans celui-ci
    old_name = models.TextField(null=True, blank=True, verbose_name=_("Old names"))

    class Meta(SubprojectReferenceValue.Meta):
        verbose_name = _("Type of structure")
        verbose_name_plural = _("Types of structure")

    def save(self, *args, **kwargs):
        result = super().save(*args, **kwargs)
        clear_color_cache()
        return result

    def get_color(self):
        """Couleur du type, sinon celle de son secteur."""
        return self.color or (self.sector.color if self.sector_id else None) or DEFAULT_TYPE_COLOR

    @classmethod
    def color_map(cls, used_only=False):
        """{type d'ouvrage: couleur} lu en base (carte, légende). `used_only` : seulement les types portés par au
        moins un sous-projet."""
        types = cls.objects.select_related('sector').order_by('name')
        if used_only:
            types = types.filter(subprojects__isnull=False).distinct()
        return {t.name: t.get_color() for t in types}

    @classmethod
    def cached_color_map(cls):
        from django.core.cache import cache
        return cache.get_or_set(TYPE_COLOR_CACHE_KEY, cls.color_map, 300)


DEFAULT_TYPE_COLOR = '#00ffff'
TYPE_COLOR_CACHE_KEY = 'subproject_type_color_map'


def clear_color_cache():
    from django.core.cache import cache
    cache.delete(TYPE_COLOR_CACHE_KEY)


class WorksType(SubprojectReferenceValue):
    """Type de travaux (`Subproject.works_type`)."""
    subproject_field = 'works_type'

    class Meta(SubprojectReferenceValue.Meta):
        verbose_name = _("Works type")
        verbose_name_plural = _("Works types")


class SubprojectTypeDesignation(SubprojectReferenceValue):
    """Désignation (`Subproject.subproject_type_designation`) : « Subproject » ou « Infrastructure », valeurs dont
    dépend la logique de l'application (sous-projet principal et ses infrastructures)."""
    subproject_field = 'subproject_type_designation'

    class Meta(SubprojectReferenceValue.Meta):
        verbose_name = _("Subproject type designation")
        verbose_name_plural = _("Subproject type designations")

    @classmethod
    def choices(cls, empty=True):
        """« Subproject » puis « Infrastructure » (ordre et libellés traduits de SUB_PROJECT_TYPE_DESIGNATION), puis
        les éventuelles autres valeurs."""
        labels = dict(SUB_PROJECT_TYPE_DESIGNATION)
        known = list(labels)
        names = sorted(cls.objects.values_list('name', flat=True), key=lambda name: (known.index(name) if name in known else len(known), name))
        values = [(name, labels.get(name, name)) for name in names]
        return [('', '')] + values if empty else values


def update_step(sender, instance, **kwargs):
    if not kwargs['created']:
        for subproject_step in instance.subprojectstep_set.get_queryset():
            subproject_step.wording = instance.wording
            subproject_step.percent = instance.percent
            subproject_step.ranking = instance.ranking
            subproject_step.save()

def create_or_update_project(sender, instance, **kwargs):
    if not kwargs['created'] and instance.id:
        sync_project_cycles(instance)


def sync_project_cycles(instance):
    """Cycles du projet alignés sur ses niveaux administratifs : un « Cycle 1 » est créé au premier niveau, les
    niveaux retirés du projet sont retirés de ses cycles. Appelé au `post_save` du projet, et après l'enregistrement
    des niveaux par les formulaires de projet (le `post_save` passe avant eux)."""
    if instance.id:
        instance_administrative_levels = instance.administrative_levels.all()
        cycle = Cycle.objects.filter(project_id=instance.id).first()

        if not cycle and instance_administrative_levels.exists():
            cycle = Cycle.objects.create(
                name="Cycle 1",
                description=f"Cycle 1 du projet ({instance.name})",
                project_id=instance.id
            )
            cycle.administrative_levels.set(instance_administrative_levels)
            cycle.save()

        elif instance_administrative_levels.exists():
            cycles =  Cycle.objects.filter(project_id=instance.id)
            project_administrative_levels = set(instance_administrative_levels.values_list('id', flat=True))
            for cycle in cycles:
                cycle_administrative_levels = cycle.administrative_levels.all()
                common_cycle_adl_ids = []
                
                if cycle_administrative_levels:
                    # Niveaux du cycle EUX-MÊMES + leurs villages en cascade. La cascade seule ne renvoie que des
                    # villages : régions, préfectures, communes et cantons disparaissaient du cycle à chaque
                    # enregistrement du projet (FA2-COSO), et la page Diagnostics du DCC affichait 0.
                    cycle_level_ids = [o.id for o in cycle_administrative_levels]
                    cycle_administrative_levels = set(cycle_level_ids) | set(
                        get_cascade_villages_ids_by_administrative_level_id(cycle_level_ids))

                    # Identifier les ID présents dans le cycle mais pas dans le projet
                    common_cycle_adl_ids = project_administrative_levels & cycle_administrative_levels
                else:
                    common_cycle_adl_ids = project_administrative_levels
                
                cycle.administrative_levels.set(AdministrativeLevel.objects.filter(id__in=common_cycle_adl_ids))
                cycle.save()

        elif not instance_administrative_levels.exists():
            cycles =  Cycle.objects.filter(project_id=instance.id)
            for cycle in cycles:
                cycle.administrative_levels.set([])
                cycle.save()

        




post_save.connect(update_step, sender=Step)
post_save.connect(create_or_update_project, sender=Project)


def add_project_levels_to_single_cycle(sender, instance, action, reverse, pk_set, **kwargs):
    """Niveaux AJOUTÉS à un projet qui n'a qu'un cycle : ajoutés aussi à ce cycle.

    `sync_project_cycles` retire des cycles les niveaux enlevés du projet mais n'y ajoute pas les nouveaux : un
    projet élargi à de nouvelles zones gardait un cycle partiel (FA2-COSO : 802 villages sur 1 601 dans son cycle),
    et le DCC, qui ne compte que les villages du projet ET du cycle, n'avait aucune statistique pour ces zones.
    Seuls les niveaux nouvellement ajoutés au projet sont repris : un niveau retiré volontairement du cycle (admin
    des cycles) n'y revient pas. Projet à plusieurs cycles : rien (chaque cycle peut couvrir une zone différente)."""
    if action != 'post_add' or not pk_set:
        return
    if reverse:   # niveau.administrative_levels_projects.add(projet…)
        pairs = [(project_id, [instance.pk]) for project_id in pk_set]
    else:         # projet.administrative_levels.add(niveaux…) / .set(...)
        pairs = [(instance.pk, list(pk_set))]
    for project_id, level_ids in pairs:
        cycles = list(Cycle.objects.filter(project_id=project_id)[:2])
        if len(cycles) == 1:
            cycles[0].administrative_levels.add(*level_ids)


m2m_changed.connect(add_project_levels_to_single_cycle, sender=Project.administrative_levels.through)