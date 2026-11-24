# Отладка погоды
import sys, os
sys.path.insert(0, r'C:\ProgramData\Noah')

from noah.web import weather_response

print("=== ОТЛАДКА ПОГОДЫ ===")
print("noah/web.py путь:", __import__('inspect').getsourcefile(weather_response))

# Проверить что в файле
path = os.path.join(__import__('os').path.dirname(__import__('inspect').getsourcefile(weather_response)), 'web.py')
print("Путь к web.py:", path)

content = open(path, 'r', encoding='utf-8').read()
print("Содержимое:")
print(content)

# Проверить ответ
mock = {'desc': 'Ясно', 'temp': 18, 'feels': 17, 'wind': 'СЗ 3 м/с', 'hum': 65}
result = weather_response('Москва', 'сейчас', mock)
print("\nРезультат:")
print(result)

# Проверить наличие мусора
if 'источник:' in result or 'Open-Meteo' in result:
    print("\n[ОШИБКА] Мусор в ответе!")
else:
    print("\n[OK] Ответ чистый")
