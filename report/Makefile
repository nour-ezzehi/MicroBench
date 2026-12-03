# Build the 4-page IEEE report.
# Tectonic (downloaded by setup.sh) is used when present; otherwise pdflatex.

ROOT := $(abspath ..)
TECTONIC := $(ROOT)/assets/tex/tectonic
TEX := ieee_report.tex
PDF := ieee_report.pdf
FIGS := figures/cold_start.pdf figures/rss_5_instances.pdf

.PHONY: all clean force

all: $(PDF)

$(PDF): $(TEX) $(FIGS)
	@if [ -x "$(TECTONIC)" ]; then \
		"$(TECTONIC)" -X compile "$(TEX)"; \
	else \
		pdflatex -interaction=nonstopmode "$(TEX)" >/dev/null; \
		pdflatex -interaction=nonstopmode "$(TEX)" >/dev/null; \
	fi
	@echo "Built $(PDF)"

clean:
	rm -f "$(PDF)" *.aux *.log *.out *.xdv
