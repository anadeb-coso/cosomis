"""Suppression d'un niveau administratif, d'un CVD ou d'une unité géographique (superutilisateurs seulement) :
page de confirmation listant tout ce qui sera supprimé ou détaché, puis suppression."""
from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse
from django.utils.translation import gettext_lazy as _
from django.views.generic import TemplateView

from administrativelevels.functions_delete import describe, delete_with_cascade, deletion_preview
from administrativelevels.models import CVD, AdministrativeLevel, GeographicalUnit
from cosomis.mixins import PageMixin
from usermanager.permissions import SuperAdminPermissionRequiredMixin


class BaseDeleteView(PageMixin, LoginRequiredMixin, SuperAdminPermissionRequiredMixin, TemplateView):
    template_name = 'delete_with_cascade.html'
    active_level1 = 'administrative_levels'
    model = None

    def get_object(self):
        if not hasattr(self, '_object'):
            self._object = get_object_or_404(self.model, pk=self.kwargs['pk'])
        return self._object

    def get_cancel_url(self):
        raise NotImplementedError

    def get_success_url(self):
        raise NotImplementedError

    def get_list(self):
        """(libellé, url) de la liste de l'objet, pour le fil d'Ariane."""
        raise NotImplementedError

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        obj = self.get_object()
        list_label, list_url = self.get_list()
        ctx['object'] = obj
        ctx['object_label'] = describe(obj)
        ctx['object_type'] = obj._meta.verbose_name
        ctx['preview'] = deletion_preview(obj)
        ctx['cancel_url'] = self.get_cancel_url()
        ctx['breadcrumb'] = [{'url': list_url, 'title': list_label}, {'url': '', 'title': self.title}]
        return ctx

    def post(self, request, *args, **kwargs):
        obj = self.get_object()
        label = describe(obj)
        if not deletion_preview(obj)['can_delete']:
            messages.error(request, _('This item cannot be deleted: other records depend on it.'))
            return redirect(request.path)
        success_url = self.get_success_url()
        total, _per_model = delete_with_cascade(obj)
        messages.success(request, _('« %(object)s » has been deleted, with %(count)s related record(s).') % {
            'object': label, 'count': max(total - 1, 0)})
        return redirect(success_url)


class AdministrativeLevelDeleteView(BaseDeleteView):
    model = AdministrativeLevel
    title = _('Delete administrative level')

    def get_list(self):
        obj = self.get_object()
        return _('Administrative levels'), f"{reverse('administrativelevels:list')}?type={obj.type}"

    def get_cancel_url(self):
        return f"{reverse('administrativelevels:detail', args=[self.get_object().pk])}?type={self.get_object().type}"

    def get_success_url(self):
        return self.get_list()[1]


class GeographicalUnitDeleteView(BaseDeleteView):
    model = GeographicalUnit
    title = _('Delete geographical unit')

    def get_list(self):
        return _('Geographical units'), reverse('administrativelevels:geographical_units_list')

    def get_cancel_url(self):
        return reverse('administrativelevels:geographical_unit_detail', args=[self.get_object().pk])

    def get_success_url(self):
        return self.get_list()[1]


class CVDDeleteView(BaseDeleteView):
    model = CVD
    title = _('Delete CVD')

    def get_list(self):
        return _('CVD'), reverse('administrativelevels:cvds_list')

    def get_cancel_url(self):
        return reverse('administrativelevels:cvd_detail', args=[self.get_object().pk])

    def get_success_url(self):
        return self.get_list()[1]
