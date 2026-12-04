"""Back up every tenant site, prune old backups and restore one site (SOS-P1-14).

One backup of a site is up to four objects in a store, named with the site and the date:

    <site>/<YYYYMMDD-HHMMSS>-database.sql.gz   the database
    <site>/<YYYYMMDD-HHMMSS>-files.tar         public files (when the site has any)
    <site>/<YYYYMMDD-HHMMSS>-private-files.tar private files (when the site has any)
    <site>/<YYYYMMDD-HHMMSS>-config.json       the site's encryption key only, so encrypted fields still read

The store is one interface (put, get, list, delete) with two kinds: LocalStore, a folder, and
SpacesStore, a DigitalOcean Spaces (S3 compatible) bucket spoken to with the standard library only
(Signature V4 over urllib; the bench has no S3 client and is shared). The Spaces keys come only from
environment variables, are never printed, logged or written, and are not handed to child commands.

    python -m sellos.provisioning.backups backup  [--local-folder DIR]
    python -m sellos.provisioning.backups prune   [--local-folder DIR] [--days 30]
    python -m sellos.provisioning.backups restore [--local-folder DIR] <site or tenant id> <new tenant id> [--stamp S]

Without --local-folder the store is Spaces. The agent never reaches Spaces: production runs the
nightly schedule (SOS-P1-14D).
"""

import argparse
import hashlib
import hmac
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import UTC, datetime, timedelta
from pathlib import Path

from sellos.provisioning import tenant_sites
from sellos.provisioning.credentials import PASSWORD_ENV, ProvisionerPasswordMissing

RETENTION_DAYS = 30
STAMP_FORMAT = "%Y%m%d-%H%M%S"
KEY_RE = re.compile(
	r"^(?P<site>[A-Za-z0-9._-]+)/"
	r"(?P<stamp>\d{8}-\d{6})-(?P<kind>database\.sql\.gz|files\.tar|private-files\.tar|config\.json)$"
)

SPACES_KEY_ENV = "SELLOS_SPACES_KEY"
SPACES_SECRET_ENV = "SELLOS_SPACES_SECRET"
SPACES_BUCKET_ENV = "SELLOS_SPACES_BUCKET"
SPACES_REGION_ENV = "SELLOS_SPACES_REGION"
SPACES_ENDPOINT_ENV = "SELLOS_SPACES_ENDPOINT"
SPACES_ENVS = (SPACES_KEY_ENV, SPACES_SECRET_ENV, SPACES_BUCKET_ENV, SPACES_REGION_ENV, SPACES_ENDPOINT_ENV)
TIMEOUT = 120
SAFE = "-_.~"


class BackupError(RuntimeError):
	pass


class SpacesKeysMissing(BackupError):
	pass


def parse_key(key):
	"""(site, stamp, kind, datetime) for a backup object key, or None when it is not one of ours."""
	match = KEY_RE.match(key)
	if not match:
		return None
	try:
		when = datetime.strptime(match["stamp"], STAMP_FORMAT).replace(tzinfo=UTC)
	except ValueError:
		return None
	return match["site"], match["stamp"], match["kind"], when


def make_key(site, stamp, kind):
	return f"{site}/{stamp}-{kind}"


# ---------------------------------------------------------------- stores


class LocalStore:
	"""A folder. Keys are paths under it."""

	def __init__(self, folder):
		self.root = Path(folder).resolve()

	def _path(self, key):
		path = (self.root / key).resolve()
		if self.root not in path.parents:
			raise BackupError("A backup key may not leave the store folder.")
		return path

	def put(self, key, source):
		path = self._path(key)
		path.parent.mkdir(parents=True, exist_ok=True)
		shutil.copyfile(source, path)

	def get(self, key, destination):
		path = self._path(key)
		if not path.is_file():
			raise BackupError(f"No backup object {key} in the store.")
		shutil.copyfile(path, destination)

	def list(self):
		if not self.root.is_dir():
			return []
		return sorted(p.relative_to(self.root).as_posix() for p in self.root.rglob("*") if p.is_file())

	def delete(self, key):
		path = self._path(key)
		path.unlink(missing_ok=True)
		if path.parent != self.root and not any(path.parent.iterdir()):
			path.parent.rmdir()


def _hmac(key, message):
	return hmac.new(key, message.encode("utf-8"), hashlib.sha256).digest()


def _canonical_query(query):
	return "&".join(
		f"{urllib.parse.quote(k, safe=SAFE)}={urllib.parse.quote(v, safe=SAFE)}"
		for k, v in sorted(query.items())
	)


def sign_v4(*, method, host, path, query, headers, payload_hash, region, access_key, secret_key, when):
	"""Return the Authorization header value for an S3 request (AWS Signature Version 4).

	headers holds every header to sign except host; the host header is added here.
	"""
	amz_date = when.strftime("%Y%m%dT%H%M%SZ")
	day = amz_date[:8]
	all_headers = {"host": host, **{k.lower(): str(v).strip() for k, v in headers.items()}}
	names = sorted(all_headers)
	canonical_headers = "".join(f"{n}:{all_headers[n]}\n" for n in names)
	signed = ";".join(names)
	canonical = "\n".join(
		[
			method,
			urllib.parse.quote(path, safe="/" + SAFE),
			_canonical_query(query),
			canonical_headers,
			signed,
			payload_hash,
		]
	)
	scope = f"{day}/{region}/s3/aws4_request"
	to_sign = "\n".join(
		["AWS4-HMAC-SHA256", amz_date, scope, hashlib.sha256(canonical.encode("utf-8")).hexdigest()]
	)
	k = _hmac(("AWS4" + secret_key).encode("utf-8"), day)
	for part in (region, "s3", "aws4_request"):
		k = _hmac(k, part)
	signature = hmac.new(k, to_sign.encode("utf-8"), hashlib.sha256).hexdigest()
	return f"AWS4-HMAC-SHA256 Credential={access_key}/{scope}, SignedHeaders={signed}, Signature={signature}"


def utc_now():
	return datetime.now(UTC)


def _local_name(element):
	return element.tag.rsplit("}", 1)[-1]


class SpacesStore:
	"""A Spaces (S3 compatible) bucket. Keys come only from the environment (SELLOS_SPACES_*)."""

	def __init__(self, env=None, clock=None):
		env = os.environ if env is None else env
		needed = (SPACES_KEY_ENV, SPACES_SECRET_ENV, SPACES_BUCKET_ENV, SPACES_REGION_ENV)
		missing = [n for n in needed if not env.get(n)]
		if missing:
			raise SpacesKeysMissing(
				"The Spaces store needs these environment variables: " + ", ".join(missing) + "."
			)
		self._access_key = env[SPACES_KEY_ENV]
		self._secret_key = env[SPACES_SECRET_ENV]
		self.bucket = env[SPACES_BUCKET_ENV]
		self.region = env[SPACES_REGION_ENV]
		endpoint = env.get(SPACES_ENDPOINT_ENV) or f"https://{self.region}.digitaloceanspaces.com"
		parsed = urllib.parse.urlparse(endpoint)
		if parsed.scheme != "https" or not parsed.hostname:
			raise BackupError("The Spaces endpoint must be an https address.")
		self.host = f"{self.bucket}.{parsed.hostname}"
		self._clock = clock or utc_now

	def __repr__(self):
		return f"SpacesStore(bucket={self.bucket!r}, region={self.region!r})"

	def _request(self, method, key="", query=None, body=None, sink=None):
		path = "/" + key
		query = query or {}
		payload_hash = "UNSIGNED-PAYLOAD" if body else hashlib.sha256(b"").hexdigest()
		when = self._clock()
		headers = {"x-amz-content-sha256": payload_hash, "x-amz-date": when.strftime("%Y%m%dT%H%M%SZ")}
		authorization = sign_v4(
			method=method,
			host=self.host,
			path=path,
			query=query,
			headers=headers,
			payload_hash=payload_hash,
			region=self.region,
			access_key=self._access_key,
			secret_key=self._secret_key,
			when=when,
		)
		url = f"https://{self.host}{urllib.parse.quote(path, safe='/' + SAFE)}"
		if query:
			url += "?" + _canonical_query(query)
		out_headers = {**headers, "Authorization": authorization}
		if body:
			out_headers["Content-Length"] = str(os.fstat(body.fileno()).st_size)
		try:
			request = urllib.request.Request(url, data=body, method=method, headers=out_headers)
			with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
				if sink is not None:
					with Path(sink).open("wb") as out:
						shutil.copyfileobj(response, out)
					return b""
				return response.read()
		except urllib.error.HTTPError as e:
			# Status only: no header, url or key goes into the message.
			raise BackupError(f"Spaces answered {e.code} for {method} {key or 'the bucket'}.") from None
		except (urllib.error.URLError, OSError):
			raise BackupError(f"Spaces could not be reached for {method} {key or 'the bucket'}.") from None

	def put(self, key, source):
		with Path(source).open("rb") as handle:
			self._request("PUT", key, body=handle)

	def get(self, key, destination):
		self._request("GET", key, sink=destination)

	def delete(self, key):
		self._request("DELETE", key)

	def list(self):
		keys, token = [], None
		while True:
			query = {"list-type": "2"}
			if token:
				query["continuation-token"] = token
			root = ET.fromstring(self._request("GET", "", query=query))
			truncated, token = False, None
			for element in root.iter():
				name = _local_name(element)
				if name == "Key" and element.text:
					keys.append(element.text)
				elif name == "IsTruncated":
					truncated = element.text == "true"
				elif name == "NextContinuationToken":
					token = element.text
			if not (truncated and token):
				return sorted(keys)


# ---------------------------------------------------------------- backup


def _child_env():
	"""The environment a Frappe command gets: no Spaces key and no provisioner password."""
	drop = set(SPACES_ENVS) | {PASSWORD_ENV}
	return {k: v for k, v in os.environ.items() if k not in drop}


def _frappe_backup(site, folder):
	bench = tenant_sites.bench_dir()
	command = [
		str(bench / "env" / "bin" / "python"),
		"-m",
		"frappe.utils.bench_helper",
		"frappe",
		"--site",
		site,
		"backup",
		"--with-files",
		"--backup-path",
		str(folder),
	]
	try:
		result = subprocess.run(
			command, cwd=bench / "sites", env=_child_env(), capture_output=True, text=True, check=False
		)
	except OSError as e:
		raise BackupError(f"The backup command for {site} could not be started: {e.strerror}.") from None
	if result.returncode != 0:
		raise BackupError(f"The backup of {site} failed with exit code {result.returncode}.")


def _find(folder, suffix):
	found = sorted(
		p
		for p in Path(folder).glob(f"*{suffix}")
		# "-files.tar" also ends the private tarball's name
		if suffix != "-files.tar" or not p.name.endswith("-private-files.tar")
	)
	return found[-1] if found else None


def backup_site(store, site, now=None):
	"""Back one tenant site up into the store. Returns the stamp."""
	if not re.fullmatch(rf"{tenant_sites.PREFIX}[a-z0-9]+\.localhost", site):
		raise BackupError(f"{site} is not a tenant site.")
	stamp = (now or datetime.now(UTC)).strftime(STAMP_FORMAT)
	with tempfile.TemporaryDirectory(prefix="sellos-backup-") as tmp:
		folder = Path(tmp)
		_frappe_backup(site, folder)
		database = _find(folder, "-database.sql.gz")
		if database is None:
			raise BackupError(f"The backup of {site} made no database file.")
		store.put(make_key(site, stamp, "database.sql.gz"), database)
		for suffix, kind in (("-files.tar", "files.tar"), ("-private-files.tar", "private-files.tar")):
			path = _find(folder, suffix)
			if path is not None:
				store.put(make_key(site, stamp, kind), path)
		config = _find(folder, "-site_config_backup.json")
		if config is not None:
			try:
				key = json.loads(config.read_text(encoding="utf-8")).get("encryption_key")
			except ValueError:
				key = None
			if key:
				only_key = folder / "config.json"
				only_key.write_text(json.dumps({"encryption_key": key}), encoding="utf-8")
				only_key.chmod(0o600)
				store.put(make_key(site, stamp, "config.json"), only_key)
	return stamp


def backup_all(store, now=None, sites=None, report=print):
	"""One backup per tenant site. Returns {site: stamp} and {site: error message}."""
	done, failed = {}, {}
	for site in tenant_sites.list_sites() if sites is None else sites:
		try:
			done[site] = backup_site(store, site, now=now)
			report(f"Backed up {site} as {done[site]}")
		except BackupError as e:
			failed[site] = str(e)
			report(f"Backup of {site} failed: {e}")
	return done, failed


# ---------------------------------------------------------------- prune


def prune(store, days=RETENTION_DAYS, now=None):
	"""Delete every backup object whose stamp is older than `days`. Returns the keys deleted.

	An object whose name is not one of ours is never touched.
	"""
	cutoff = (now or datetime.now(UTC)) - timedelta(days=days)
	deleted = []
	for key in store.list():
		parsed = parse_key(key)
		if parsed and parsed[3] < cutoff:
			store.delete(key)
			deleted.append(key)
	return deleted


# ---------------------------------------------------------------- restore


def available(store, site):
	"""{stamp: [kinds]} for a site, from the store."""
	found = {}
	for key in store.list():
		parsed = parse_key(key)
		if parsed and parsed[0] == site:
			found.setdefault(parsed[1], []).append(parsed[2])
	return found


def _extract_files(tarball, site_dir):
	"""Unpack a files tarball into the new site's folder, keeping only public/ and private/ paths."""
	root = site_dir.resolve()
	with tarfile.open(tarball) as archive:
		for member in archive:
			if not member.isfile():
				continue
			parts = [p for p in Path(member.name).parts if p not in (".", "/")]
			if ".." in parts:
				raise BackupError("A backup file path leaves the site folder.")
			index = next((i for i, p in enumerate(parts) if p in ("public", "private")), None)
			if index is None:
				continue
			target = root.joinpath(*parts[index:]).resolve()
			if root not in target.parents:
				raise BackupError("A backup file path leaves the site folder.")
			target.parent.mkdir(parents=True, exist_ok=True)
			with archive.extractfile(member) as source, target.open("wb") as out:
				shutil.copyfileobj(source, out)


def _restore_encryption_key(site_dir, config_path):
	key = json.loads(config_path.read_text(encoding="utf-8")).get("encryption_key")
	if not key:
		return
	config_file = site_dir / "site_config.json"
	config = json.loads(config_file.read_text(encoding="utf-8"))
	config["encryption_key"] = key
	config_file.write_text(json.dumps(config, indent=1), encoding="utf-8")


def restore(store, source, new_tenant_id, stamp=None):
	"""Recreate a backed up site as a new tenant site. `source` is a site name or a tenant id.

	Returns the new site's name. The new site must not exist.
	"""
	source_site = source if source.endswith(".localhost") else tenant_sites.names(source)[0]
	new_site, _ = tenant_sites.names(new_tenant_id)
	if new_site in tenant_sites.list_sites():
		raise BackupError(f"{new_site} already exists; a restore never overwrites a site.")
	stamps = available(store, source_site)
	chosen = stamp or (max(stamps) if stamps else None)
	if chosen is None or "database.sql.gz" not in stamps.get(chosen, []):
		raise BackupError(f"There is no backup of {source_site}" + (f" at {stamp}." if stamp else "."))
	with tempfile.TemporaryDirectory(prefix="sellos-restore-") as tmp:
		folder = Path(tmp)
		paths = {}
		for kind in stamps[chosen]:
			paths[kind] = folder / kind
			store.get(make_key(source_site, chosen, kind), paths[kind])
		tenant_sites.create(new_tenant_id, source_sql=str(paths["database.sql.gz"]))
		try:
			site_dir = tenant_sites.bench_dir() / "sites" / new_site
			for kind in ("files.tar", "private-files.tar"):
				if kind in paths:
					_extract_files(paths[kind], site_dir)
			if "config.json" in paths:
				_restore_encryption_key(site_dir, paths["config.json"])
		except Exception:
			tenant_sites.drop(new_tenant_id)
			raise
	return new_site


# ---------------------------------------------------------------- command line

USAGE = (
	"usage: backups backup | prune [--days N] | restore <site or tenant id> <new tenant id> [--stamp S]"
	"  (each takes --local-folder DIR; without it the store is Spaces)"
)


def main(argv=None):
	parser = argparse.ArgumentParser(prog="backups", usage=USAGE)
	parser.add_argument("command", choices=("backup", "prune", "restore"))
	parser.add_argument("names", nargs="*")
	parser.add_argument("--local-folder")
	parser.add_argument("--days", type=int, default=RETENTION_DAYS)
	parser.add_argument("--stamp")
	args = parser.parse_args(sys.argv[1:] if argv is None else argv)
	try:
		store = LocalStore(args.local_folder) if args.local_folder else SpacesStore()
		if args.command == "backup":
			_, failed = backup_all(store)
			return 1 if failed else 0
		if args.command == "prune":
			for key in prune(store, days=args.days):
				print(f"Pruned {key}")
			return 0
		if len(args.names) != 2:
			print(USAGE, file=sys.stderr)
			return 2
		print(f"Restored as {restore(store, args.names[0], args.names[1], stamp=args.stamp)}")
		return 0
	except SpacesKeysMissing as e:
		print(str(e), file=sys.stderr)
		return 3
	except tenant_sites.TenantNameError as e:
		print(str(e), file=sys.stderr)
		return 2
	except ProvisionerPasswordMissing as e:
		print(str(e), file=sys.stderr)
		return 3
	except (BackupError, tenant_sites.TenantSiteError) as e:
		print(str(e), file=sys.stderr)
		return 1


if __name__ == "__main__":
	sys.exit(main())
