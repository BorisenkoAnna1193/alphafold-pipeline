class Config:
    # Flask сам пробегается по всем атрибутам класса Config, 
    # написанным ЗАГЛАВНЫМИ БУКВАМИ, и забирает их значения 
    # себе в словарь настроек.
    
    SQLALCHEMY_DATABASE_URI = "sqlite:///downloads.db"
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    
    # Лимиты для API
    UNIPROT_CALLS = 5
    UNIPROT_PERIOD = 1.0
    
    ALPHAFOLD_CALLS = 3
    ALPHAFOLD_PERIOD = 1.0
    