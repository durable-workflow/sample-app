package bootstrap

import (
	dwlaravel "go.durable-workflow.com/sdk/integrations/laravel"
	laravel "go.laravel.com"
	"go.laravel.com/config"
	"go.laravel.com/db"
	"go.laravel.com/db/sqlite"

	"app/database/migrations"
	"app/durable"
	"app/resources"
	"app/routes"
	"app/services"
)

func Options() laravel.Options {
	return laravel.Options{
		Packages: []laravel.Package{dwlaravel.New(durable.Register)},
		Routes: laravel.Routes{
			Web:       routes.Web,
			API:       routes.API,
			APIPrefix: "/orders",
			Health:    "/healthz",
		},
		Configure: configure,
		Views:     resources.Views,

		Drivers:    []db.Driver{sqlite.Driver},
		Migrations: migrations.All,

		Services: laravel.BuildServices(services.New),
	}
}

func configure(cfg *config.Config, env *config.Env) {
	cfg.Server.Port = env.Int("PORT", cfg.Server.Port)
}
