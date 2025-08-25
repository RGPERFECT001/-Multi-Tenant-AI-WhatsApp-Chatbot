import requests
import configparser
import os

# Get the absolute path to the global.ini file
script_dir = os.path.dirname(os.path.abspath(__file__))
config_path = os.path.join(script_dir, 'global.ini')

config = configparser.ConfigParser()
config.read(config_path)
print(config.sections())
API_KEY = config['body_heal']['api_token']
print(API_KEY)

# Example usage of the CalorieNinja API to get nutrition information for a query
# api_url = 'https://api.calorieninjas.com/v1/nutrition?query='
# query = '3lb carrots and a chicken sandwich'
# response = requests.get(api_url + query, headers={'X-Api-Key': 'API_KEY'})
# if response.status_code == requests.codes.ok:
#     print(response.text)
# else:
#     print("Error:", response.status_code, response.text)

#code to read response from file and print output in another file
with open('response.txt', 'r') as file:
    data = file.read()
    print(data)

api_url = 'https://api.calorieninjas.com/v1/nutrition?query='
query = data
response = requests.get(api_url + query, headers={'X-Api-Key': API_KEY})
if response.status_code == requests.codes.ok:
    print(response.text)
else:
    print("Error:", response.status_code, response.text)

with open('output.txt', 'w') as file:
    file.write(response.text)
    print("Output written to output.txt")
