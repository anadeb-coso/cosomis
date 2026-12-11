from django.db.models import Count
from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView

from usermanager.api.auth.login import CheckUserSerializer
from subprojects.models import WorksType


class RestGetWorksTypes(APIView):
    """Liste de référence des types de travaux (WorksType), avec le nombre de sous-projets qui portent chacun.
    Lue par le PDL pour repérer les types de travaux qu'il n'a pas encore (Anomalies de données)."""
    throttle_classes = ()
    permission_classes = ()
    serializer_class = CheckUserSerializer

    def post(self, request, *args, **kwargs):
        serializer = self.serializer_class(data=request.data, context={'request': request})
        serializer.is_valid(raise_exception=True)

        works_types = WorksType.objects.annotate(subprojects_count=Count('subprojects')).order_by('name')
        return Response(
            [{'name': works_type.name, 'subprojects_count': works_type.subprojects_count} for works_type in works_types],
            status=status.HTTP_200_OK,
        )
