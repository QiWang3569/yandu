"""Contract for the fixed synthetic inventory used by the 2.3 replay."""
from pydantic import Field, field_validator

from app.schemas import ItemCreate


class PoolItem(ItemCreate):
    id: str = Field(min_length=1, max_length=36)
    # An inventory snapshot can contain a shorter description than a new listing.
    description: str = Field(min_length=1, max_length=3000)
    tags: list[str] = Field(max_length=8)
    condition_grade: str
    images: list[str] = Field(default_factory=list, max_length=0)

    @field_validator('price', mode='before')
    @classmethod
    def json_price(cls, value):
        if type(value) not in (int, float):
            raise ValueError('price must be a JSON number in yuan')
        return value

    @classmethod
    def from_row(cls, row):
        item = cls.model_validate({key: value for key, value in row.items() if key != '_line'})
        # Frozen records must already contain the spelling and tags that replay uses.
        for key in ('id', 'title', 'description', 'category', 'campus', 'condition_grade', 'tags'):
            if getattr(item, key) != row[key]:
                raise ValueError(f'{key} is not in canonical form')
        return item
