"""frontend_server URL Configuration

The `urlpatterns` list routes URLs to views. For more information please see:
    https://docs.djangoproject.com/en/2.2/topics/http/urls/
Examples:
Function views
    1. Add an import:  from my_app import views
    2. Add a URL to urlpatterns:  path('', views.home, name='home')
Class-based views
    1. Add an import:  from other_app.views import Home
    2. Add a URL to urlpatterns:  path('', Home.as_view(), name='home')
Including another URLconf
    1. Import the include() function: from django.urls import include, path
    2. Add a URL to urlpatterns:  path('blog/', include('blog.urls'))
"""

from django.conf import settings
from django.contrib import admin
from django.urls import path, re_path
from translator import views as translator_views

urlpatterns = [
    # API endpoints (backend-driven simulation)
    path("api/movements/", translator_views.api_movements, name="api_movements"),
    path("api/status/", translator_views.api_status, name="api_status"),
    path("api/save/", translator_views.api_save, name="api_save"),
    path("api/simulate/", translator_views.api_simulate, name="api_simulate"),
    path("api/start/", translator_views.api_start, name="api_start"),
    path("api/stop/", translator_views.api_stop, name="api_stop"),
    path("api/budget/", translator_views.api_budget, name="api_budget"),
    path("api/saves/", translator_views.api_saves, name="api_saves"),
    path("api/outside/", translator_views.api_outside, name="api_outside"),
    path("api/feed/", translator_views.api_feed, name="api_feed"),
    path("api/diary/", translator_views.api_diary, name="api_diary"),
    path("api/voice/", translator_views.api_voice, name="api_voice"),
    path("api/voice/voices/", translator_views.api_voice_voices, name="api_voice_voices"),
    path("api/voice/settings/", translator_views.api_voice_settings, name="api_voice_settings"),
    path("api/bagis/", translator_views.api_bagis, name="api_bagis"),
    path("api/bagis/deneme/", translator_views.api_bagis_deneme, name="api_bagis_deneme"),
    path("api/secrets/", translator_views.api_secrets, name="api_secrets"),
    # Page views
    path("ayarlar", translator_views.ayarlar, name="ayarlar"),
    re_path(r"^$", translator_views.landing, name="landing"),
    re_path(r"^simulator_home$", translator_views.home, name="home"),
]

# Development tools: unauthenticated, they dump persona memory (replay, demo,
# persona state) or write files (path tester). Gone (404) when DEBUG=0.
if settings.DEBUG:
    urlpatterns += [
        re_path(
            r"^demo/(?P<sim_code>[\w-]+)/(?P<step>[\w-]+)/(?P<play_speed>[\w-]+)/$",
            translator_views.demo,
            name="demo",
        ),
        re_path(
            r"^replay/(?P<sim_code>[\w-]+)/(?P<step>[\w-]+)/$",
            translator_views.replay,
            name="replay",
        ),
        re_path(
            r"^replay_persona_state/(?P<sim_code>[\w-]+)/(?P<step>[\w-]+)/(?P<persona_name>[\w-]+)/$",
            translator_views.replay_persona_state,
            name="replay_persona_state",
        ),
        re_path(r"^path_tester/$", translator_views.path_tester, name="path_tester"),
        re_path(
            r"^path_tester_update/$",
            translator_views.path_tester_update,
            name="path_tester_update",
        ),
        path("admin/", admin.site.urls),
    ]
