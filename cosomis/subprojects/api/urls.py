from django.urls import path

from . import views, views_steps, views_files, views_diagnostic, views_references

app_name = 'subprojects'

urlpatterns = [
    path('get-subprojects-by-user/', views.RestGetSubprojectsByUser.as_view(), name="get_subprojects_by_user"),
    path('get-subprojects-diagnostic-summary-by-user/', views_diagnostic.RestGetSubprojectsDiagnosticSummaryByUser.as_view(), name="get_subprojects_diagnostic_summary_by_user"),
    path('get-subprojects-diagnostic-list-by-user/', views_diagnostic.RestGetSubprojectsDiagnosticListByUser.as_view(), name="get_subprojects_diagnostic_list_by_user"),
    path('get-subprojects-simple-by-user/', views.RestGetSubprojectsByUserSimple.as_view(), name="get_subprojects_simple_by_user"),
    path('get-subproject-by-user/<int:pk>/', views.RestGetSubprojectByUser.as_view(), name="get_subproject_by_user"),
    path('save-subproject-geolocation/<int:pk>/', views.SaveSubprojectsGeoLocation.as_view(), name="save_subproject_geolocation"),

    path('get-steps/', views_steps.RestGetSteps.as_view(), name="get_steps"),
    path('get-subproject-steps/<int:subproject_id>/', views_steps.RestGetSubprojectSteps.as_view(), name="get_subproject_steps"),
    path('save-subproject-step/', views_steps.RestSaveSubprojectStep.as_view(), name="save_subproject_steps"),

    path('get-subproject-levels/<int:subproject_id>/', views_steps.RestGetSubprojectLevels.as_view(), name="get_subproject_levels"),
    path('get-subproject-levels/<int:subproject_id>/<int:subproject_step_id>/', views_steps.RestGetSubprojectLevelsBySubprojectStepId.as_view(), name="get_subproject_levels_subproject_step_id"),
    path('save-subproject-level/', views_steps.RestSaveSubprojectLevel.as_view(), name="save_subproject_level"),

    path('save-subproject/', views.RestSaveSubproject.as_view(), name="save_subproject"),
    
    path('get-file-comments/<int:pk>/', views_files.RestGetFileComments.as_view(), name="get_file_comments"),

    path('get-works-types/', views_references.RestGetWorksTypes.as_view(), name="get_works_types"),
    
]


