.PHONY: bootstrap deps build publish serve validate

bootstrap:
	./scripts/bootstrap-web-toolchain.sh

deps:
	./scripts/fetch-web-dependencies.sh

build:
	./scripts/build-web.sh --incremental

publish:
	./scripts/build-web.sh

serve:
	./scripts/serve-web-build.sh artifacts/webleste-web

validate:
	./scripts/validate-web-build.sh artifacts/webleste-web
