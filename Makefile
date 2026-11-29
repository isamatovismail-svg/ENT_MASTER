run:
	python3 run.py

share:
	python3 run.py --share

site:
	python3 run.py site

bot:
	python3 run.py bot

seed:
	python3 run.py seed

test:
	python3 -m unittest tests

backup:
	python3 -m server.backup

admin:
	python3 run.py admin $(login)
