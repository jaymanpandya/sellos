"""The WhatsApp bots, authored as flows (SOS-P6-16).

Every bot is a file in `flows/`: a name, a description, the templates it sends and its graph. The graph is the
data the flow engine (`sellos.whatsapp.flows`) runs and the builder opens. There is no bot code here: `loader`
only reads the files and puts them in the engine as flows, with a Published version.
"""
