# config

This folder is mounted into the Thermos container and holds:

* `config.json`: your zones. You create this; see [Configuration](../README.md#configuration).
* `accessory.state`: the HomeKit pairing, created by Thermos on first start. Keep it, or
  you'll have to remove and re-add Thermos in the Home app.

Both files are kept out of git.
