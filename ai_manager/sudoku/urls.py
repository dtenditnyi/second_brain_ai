from django.urls import path

from . import views

urlpatterns = [
    path("", views.home, name="sudoku_home"),
    path("new/", views.new_game, name="sudoku_new"),
    path("stats/", views.stats_page, name="sudoku_stats"),
    path("game/<int:game_id>/", views.game_page, name="sudoku_game"),
    path("game/<int:game_id>/replay/", views.replay_page, name="sudoku_replay"),
    path("api/games/<int:game_id>/", views.api_game, name="sudoku_api_game"),
    path("api/games/<int:game_id>/events/", views.api_events, name="sudoku_api_events"),
    path("api/settings/", views.api_settings, name="sudoku_api_settings"),
    path("api/export/", views.api_export, name="sudoku_api_export"),
]
