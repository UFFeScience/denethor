from sqlalchemy import Column, Integer, String, Float, TIMESTAMP, Text, UniqueConstraint
from sqlalchemy.orm import relationship
from sqlalchemy.sql.schema import ForeignKey
from sqlalchemy.sql.sqltypes import DateTime
from datetime import datetime
from sqlalchemy.ext.declarative import declarative_base

Base = declarative_base()

class BaseModel(Base):
    __abstract__ = True

    @classmethod
    def from_dict(cls, dict_values):
        """
        Create an instance of the class from a dictionary of values.
        Args:
            dict_values (dict): A dictionary containing attribute names and values.
        Returns:
            An instance of the class with attributes set according to the dictionary.
        Raises:
            TypeError: If dict_values is not a dictionary.
            ValueError: If no attributes in the dictionary belong to the class.
        """
        # dict_values must be a dictionary
        if not isinstance(dict_values, dict):
            raise TypeError("dict_values must be a dictionary")
        
        # Keep only the attributes that belong to the class
        filtered_dict = {k: v for k, v in dict_values.items() if hasattr(cls, k)}
        
        if not filtered_dict or len(filtered_dict) == 0:
            raise ValueError("No attributes found in the dictionary that belong to the class")
        
        # Instance of the class with the attributes that belong to it
        return cls(**filtered_dict)

    
    
    def set_attributes_from_dict(self, dict_values):
        """
        Updates the attributes of the instance based on the provided dictionary.

        Args:
            dict_values (dict): A dictionary containing key-value pairs where the key is the attribute name
                                and the value is the value to be set for that attribute.

        Note:
            Only the attributes that already exist in the instance will be updated. Any key in the dictionary
            that does not correspond to an existing attribute will be ignored.
        """
        filtered_dict = {k: v for k, v in dict_values.items() if hasattr(self, k)}
        for key, value in filtered_dict.items():
            setattr(self, key, value)
