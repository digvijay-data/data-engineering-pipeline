.PHONY: install demo full test lint app
install:
	pip install -e ".[app,dev]"
demo:            ## three months of the smallest city, about 11 MB
	rideflow run --city jersey_city --start 2026-03 --end 2026-05
full:            ## everything, about 1 GB of downloads
	rideflow run
test:
	pytest -q
lint:
	ruff check . && ruff format --check .
app:
	streamlit run app/streamlit_app.py
